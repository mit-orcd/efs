#!/usr/bin/env python3
"""K256 (1.1): where the time of one open(O_CREAT|O_EXCL) goes. Three members on one host, TCP, one mount on
member 1. Arms alternate: build (fault efsd, plain efsd) x leaders (both on member 1, or on 1 and 2) x load
(1, 8, 32 processes in one directory; 8 processes each in its own). Each run is a new cluster; load --seconds.
TREE is patched with create_steps_patch.py and built with `make all tests/faults/efsd`.
Usage: EFS_STORE_ROOT=<run> TMPDIR=<run>/tmp EFS_MOUNT_ROOT=<mounts> create_steps.py TREE OUT.jsonl [--rounds 3]
       create_steps.py --fsync DIR      (bare fdatasync() of 4 KiB on the drive of DIR)
       create_steps.py --table OUT.jsonl"""
import bisect, json, multiprocessing, os, re, shutil, statistics, subprocess, sys, tempfile, time, traceback
from pathlib import Path


def quantile(bins, q):
    left = q * sum(bins)
    for i, n in enumerate(bins):
        left -= n
        if left <= 0 and n:
            return i
    return None


def fsync_one(path, n, preallocated, q):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    if preallocated:
        os.write(fd, bytes(4096 * n))
        os.fsync(fd)
    us = []
    for i in range(n):
        t = time.monotonic_ns()
        os.pwrite(fd, b'x' * 4096, i * 4096)
        os.fdatasync(fd)
        us.append((time.monotonic_ns() - t) // 1000)
    os.close(fd)
    os.unlink(path)
    q.put(us)


def fsync_cost(d, n=500):
    ctx, out = multiprocessing.get_context('fork'), {}
    for shape in ('append', 'overwrite'):
        for writers in (1, 6):
            q = ctx.Queue()
            ps = [ctx.Process(target=fsync_one, args=(f'{d}/fsync-{shape}-{i}', n, shape == 'overwrite', q))
                  for i in range(writers)]
            for p in ps:
                p.start()
            us = sorted(x for _ in ps for x in q.get(timeout=300))
            for p in ps:
                p.join()
            out[f'{shape}-{writers}'] = dict(n=len(us), median_us=us[len(us) // 2], p90_us=us[len(us) * 9 // 10],
                                             max_us=us[-1])
    return out


def child(base, first, procs, until, q):
    opens, closes, spans, n = [], [], [], 0
    try:
        while time.monotonic() < until:
            t0 = time.monotonic_ns()
            fd = os.open(f'{base}/f{first + n * procs:07d}', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            t1 = time.monotonic_ns()
            os.close(fd)
            opens.append((t1 - t0) // 1000)
            closes.append((time.monotonic_ns() - t1) // 1000)
            if procs == 1 and 20 <= n < 220:
                spans.append((t0 // 1000, t1 // 1000))
            n += 1
        q.put((opens, closes, None, spans))
    except Exception as exc:
        q.put((opens, closes, repr(exc), spans))


def obs(log, prefix):
    out = []
    for line in log.read_text(errors='replace').splitlines():
        at = line.find(prefix + ' {')
        if at >= 0:
            out.append(json.loads(line[at + len(prefix) + 1:]))
    return out


def window(rows, start_us, end_us):
    """the last cumulative line at or before the load and the first after it"""
    a = [r for r in rows if r['mono_us'] <= start_us]
    b = [r for r in rows if r['mono_us'] >= end_us]
    assert a and b, ('no stats line around the load', len(a), len(b))
    return a[-1], b[0]


def server_stats(c, start_us, end_us):
    out = {}
    for i in (1, 2, 3):
        log = c.dir / f'n{i}.log'
        a, b = window(obs(log, 'kp-obs'), start_us, end_us)
        kp = {}
        for key, v in b.items():
            if key != 'mono_us':
                old = a.get(key, [0] * len(v))
                kp[key] = [x - y for x, y in zip(v, old)]
        a, b = window(obs(log, 'batch-obs'), start_us, end_us)
        hist = {}
        for key, v in b['hist'].items():
            u = a['hist'][key]
            if v['n'] > u['n']:
                hist[key] = dict(n=v['n'] - u['n'], sum=v['sum'] - u['sum'], max_since_start=v['max'],
                                 bins=[x - y for x, y in zip(v['bins'], u['bins'])])
        counters = {k: v - a['counters'][k] for k, v in b['counters'].items() if v > a['counters'][k]}
        out[i] = dict(kp=kp, hist=hist, counters=counters)
    return out


def requests(c, i):
    return sorted(tuple(map(int, m)) for m in
                  re.findall(r'kp-t (\d+) (\d+) (\d+) (\d+)$', (c.dir / f'n{i}.log').read_text(errors='replace'), re.M))


def inflight(rows, a, b, want):
    """time-weighted mean and maximum number of matching requests in service between a and b"""
    edges = []
    for t0, us, typ, op in rows:
        if want(typ, op) and t0 < b and t0 + us > a:
            edges += [(max(t0, a), 1), (min(t0 + us, b), -1)]
    cur = high = area = 0
    last = a
    for t, d in sorted(edges):
        area += cur * (t - last)
        cur, last = cur + d, t
        high = max(high, cur)
    return [round(area / (b - a), 2), high]


def timeline(c, spans):
    """the requests each member served inside the measured open() calls (one process, so they are that call's, or
    background work beside it): per member, message type and command byte, per open: count, start offset, duration"""
    acc, samples, last = {}, [[] for _ in spans[:3]], {}
    every = []
    for i in (1, 2, 3):
        rows = requests(c, i)
        starts = [r[0] for r in rows]
        every += [(t0, us, i, typ, op) for t0, us, typ, op in rows]
        for s, (a, b) in enumerate(spans):
            for t0, us, typ, op in rows[bisect.bisect_left(starts, a):bisect.bisect_right(starts, b)]:
                if s < 3:
                    samples[s].append((t0 - a, us, i, typ, op))
                v = acc.setdefault((i, typ, op), [0, 0, 0, 0])
                v[0] += 1
                v[1] += t0 - a
                v[2] += us
                v[3] += t0 + us <= b
    n = len(spans)
    every.sort()
    starts = [r[0] for r in every]
    for a, b in spans:  # which request ended last before the open() returned, and how long before
        done = [(t0 + us, i, typ, op) for t0, us, i, typ, op in every[bisect.bisect_left(starts, a):bisect.bisect_right(starts, b)]
                if t0 + us <= b]
        if done:
            end, i, typ, op = max(done)
            v = last.setdefault((i, typ, op), [0, 0])
            v[0] += 1
            v[1] += b - end
    return dict(open_us=sum(b - a for a, b in spans) // n, n=n,
                samples=[dict(open_us=b - a, served=sorted(x)) for (a, b), x in zip(spans, samples)],
                last_before_return=[dict(member=k[0], type=k[1], op=k[2], opens=v[0], gap_us=v[1] // v[0])
                                    for k, v in sorted(last.items(), key=lambda kv: -kv[1][0])],
                served=[dict(member=i, type=typ, op=op, per_open=round(v[0] / n, 2), at_us=v[1] // v[0],
                             took_us=v[2] // v[0], ended_inside=round(v[3] / v[0], 2))
                        for (i, typ, op), v in sorted(acc.items(), key=lambda kv: kv[1][1] / kv[1][0])])


def run(k, tree, build, arm, load, r, seconds):
    procs, own = load
    work = Path(tempfile.mkdtemp(prefix='efs-k256s-', dir=os.environ.get('TMPDIR')))
    env = {a: b for a, b in os.environ.items() if not a.startswith('EFS_TEST_')}
    env.update(EFS_TRANSPORT='tcp', EFS_BATCH_OBS='1')
    k.EFSD = tree / ('tests/faults/efsd' if build == 'fault' else 'efsd')
    ids = [1, 2, 3]
    c = k.Cluster(work, 'c', ids, env)
    m = None
    try:
        c.start(1, quota='8G')
        for i in ids[1:]:
            c.start(i, join=1, quota='8G')
        c.wait_voters(ids, lambda n, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0,), timeout=30)
        k.place_leaders(c, 1 if arm == 'together' else 2, groups=(2,), timeout=30)
        m = k.Mount(c, 1, 'm')
        dirs = [m.path / (f'd{i}' if own else 'd') for i in range(procs)]
        for d in set(dirs):
            d.mkdir()
        time.sleep(7)  # one stats line after the set-up (the daemons print every 5 s)
        ctx = multiprocessing.get_context('fork')
        q = ctx.Queue()
        start = time.monotonic()
        ps = [ctx.Process(target=child, args=(dirs[i], i, procs, start + seconds, q)) for i in range(procs)]
        for p in ps:
            p.start()
        got = [q.get(timeout=seconds + 120) for _ in ps]
        for p in ps:
            p.join()
        end = time.monotonic()
        errors = [g[2] for g in got if g[2]]
        assert not errors, errors
        opens = sorted(x for g in got for x in g[0])
        closes = sorted(x for g in got for x in g[1])
        time.sleep(11)  # two more stats lines
        by_id = {c.node_id(i): i for i in ids}
        led = c.leader_placement(1)
        queue = {}
        for i in (1, 2, 3):
            rows = requests(c, i)
            for name, want in (('create', lambda t, o: t == 125), ('raft_submit', lambda t, o: t == 95),
                               ('all_client', lambda t, o: t not in (93, 94, 95))):
                queue[f'{i}:{name}'] = inflight(rows, int(start * 1e6), int(end * 1e6), want)
        row = dict(build=build, arm=arm, procs=procs, own_dirs=own, round=r, files=len(opens),
                   seconds=round(end - start, 3), files_per_s=round(len(opens) / (end - start), 1),
                   open_us=dict(mean=sum(opens) // len(opens), median=opens[len(opens) // 2],
                                p99=opens[len(opens) * 99 // 100]),
                   open_ms_bins=[sum(1 for x in opens if min(x // 1000, 99) == b) for b in range(100)],
                   close_us=dict(mean=sum(closes) // len(closes), median=closes[len(closes) // 2]),
                   leaders=[by_id[led[0]], by_id[led[2]]], mount_member=1,
                   members=server_stats(c, int(start * 1e6), int(end * 1e6)),
                   inflight=queue, timeline=timeline(c, got[0][3]) if procs == 1 else None)
    finally:
        if m is not None:
            subprocess.run(['fusermount3', '-u', str(m.path)], check=False)
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)
    return row


def table(path):
    cells = {}
    for line in open(path):
        r = json.loads(line)
        cells.setdefault((r['build'], r['procs'], r['own_dirs'], r['arm']), []).append(r)
    for key, rows in sorted(cells.items()):
        rate = [x['files_per_s'] for x in rows]
        med = lambda f: round(statistics.median(f(x) for x in rows) / 1000, 2)
        print('%-5s procs=%-2d own=%d %-8s files/s %.0f (%.0f-%.0f) n=%d open ms mean %.2f p99 %.2f' % (
            *key[:2], key[2], key[3], statistics.median(rate), min(rate), max(rate), len(rows),
            med(lambda x: x['open_us']['mean']), med(lambda x: x['open_us']['p99'])))


if sys.argv[1] == '--fsync':
    print(json.dumps(fsync_cost(sys.argv[2])))
    sys.exit()
if sys.argv[1] == '--table':
    table(sys.argv[2])
    sys.exit()
tree, out = Path(sys.argv[1]).resolve(), sys.argv[2]
rounds = int(sys.argv[sys.argv.index('--rounds') + 1]) if '--rounds' in sys.argv else 3
seconds = float(sys.argv[sys.argv.index('--seconds') + 1]) if '--seconds' in sys.argv else 10
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402

arms = [(b, a, load) for load in ((1, False), (8, False), (32, False), (8, True))
        for a in ('together', 'split') for b in ('fault', 'plain')]
if '--smoke' in sys.argv:
    arms, rounds = [('fault', 'together', (8, False)), ('plain', 'split', (1, False))], 1
for r in range(rounds):
    for b, a, load in (arms if r % 2 == 0 else arms[::-1]):
        try:
            row = run(k, tree, b, a, load, r, seconds)
        except Exception:
            traceback.print_exc()
            print('RUN-FAILED', b, a, load, 'round', r, flush=True)
            continue
        with open(out, 'a') as f:
            f.write(json.dumps(row) + '\n')
        print(b, a, load, 'round', r, 'files/s', row['files_per_s'], 'open ms',
              row['open_us']['mean'] / 1000, 'leaders', row['leaders'], flush=True)
print('SERIES-DONE')
