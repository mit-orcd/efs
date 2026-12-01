#!/usr/bin/env python3
"""python3 window.py data <built tree> <out dir> <GiB per member> <two-member runs> <one-member runs>
python3 window.py rebuild <built tree> <out dir> <runs>
python3 window.py report <out dir> [<out dir> ...]

data: one three-member loopback TCP cluster, filled once with twice <GiB> of random file data (2+1: each member then
stores about <GiB>). Each run SIGKILLs members 2 and 3 (one-member runs: 2 and 3 in turn), starts them again after
EFS_DOWN_S (default 10) seconds and, from the moment all three answer `efs-mgmt raft-status`, creates a 128 KiB file
every 0.5 s (open O_CREAT|O_EXCL, write, fsync, close) until every restarted member has logged `fence cleared` and 5 s
more. Recorded: when the last failed call returned, when each fence cleared and each recovery phase began, what another
mount reads of every file, and the retry of fsync() on the failed descriptors. The run's files are then removed.

rebuild: a new cluster per run, one member killed and started again with nothing using the mount, then four 1 MiB files
at 0.5 s intervals from the same moment and no further call on them. `efs-mgmt status` is polled until `Degraded
chunks` is 0 (180 s at most). Then the other non-mount member is SIGKILLed and a new mount reads the files: with it
down, a chunk reads only if the restarted member holds its fragment.

All file calls of the series are made by a child process that starts no program (see restart.py). Stores are deleted
with EFS_RUN_RM (default `rm -rf`). EFS_EVIDENCE_PORTS=lo-hi is required. Linux, FUSE.
"""
import json, os, re, shutil, signal, subprocess, sys, tempfile, threading, time
from datetime import datetime
from pathlib import Path

import restart as r

SMALL, WRITERS = 128 << 10, 8
EVERY = float(os.environ.get('EFS_EVERY', '0.5'))  # seconds between two files of a series
VOTERS = lambda i, v: v == {0: (1, 7), 2: (1, 7)}


def worker(mnt, seed, size):
    r.SIZE = int(size)
    kept = {}
    for line in sys.stdin:
        cmd, *args = json.loads(line)
        out = None
        if cmd == 'series':  # until `count` files, or (count 0) until the stop file exists
            t0, stop, count = args
            recs, threads = [], []
            while len(recs) < count if count else not os.path.exists(stop):
                time.sleep(max(0.0, t0 + len(recs) * EVERY - time.monotonic()))  # the interval between two files
                rec = {'name': 's%05d' % len(recs), 'calls': []}
                t = threading.Thread(target=r.one_file, daemon=True, args=(
                    os.path.join(mnt, rec['name']), r.content(seed, rec['name']), t0, rec, kept))
                t.start()
                recs.append(rec)
                threads.append(t)
            end = time.monotonic() + 120
            for t in threads:
                t.join(max(0.1, end - time.monotonic()))
            out = {'files': recs, 'stuck': [x['name'] for x, t in zip(recs, threads) if t.is_alive()]}
        elif cmd == 'retry':
            t0 = args[0]
            out = {n: {'retry_fsync': r.timed(t0, os.fsync, fd), 'retry_close': r.timed(t0, os.close, fd)}
                   for n, fd in sorted(kept.items())}
            kept.clear()
        elif cmd == 'unlink':
            for n in args[0]:
                os.unlink(os.path.join(mnt, n))
        print(json.dumps(out), flush=True)


def fill(path, size):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    left = int(size)
    while left:
        left -= os.write(fd, os.urandom(min(4 << 20, left)))
    os.fsync(fd)
    os.close(fd)


class Worker:
    def __init__(self, mnt, seed, size):
        self.p = subprocess.Popen([sys.executable, '-u', __file__, 'worker', str(mnt), seed, str(size)],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def send(self, *cmd):
        self.p.stdin.write(json.dumps(cmd) + '\n')
        self.p.stdin.flush()

    def answer(self):
        line = self.p.stdout.readline()
        assert line, 'the worker ended'
        return json.loads(line)

    def close(self):
        self.p.stdin.close()
        try:
            self.p.wait(timeout=60)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()


TS = re.compile(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d+Z')


def stamp(line):
    return datetime.fromisoformat(TS.search(line).group().replace('Z', '+00:00')).timestamp()


def last_start(c, i):
    return (c.dir / ('n%d.log' % i)).read_text(errors='replace').rsplit('==== start', 1)[1]


def recovery(text):
    """From one daemon run's log: phase begin times, fragments checked, fence time (all wall clock), or None."""
    out = {'phases': {}, 'waits': 0}
    at = None
    for x in text.splitlines():
        # two threads' lines can interleave: a message without its time follows the line that got both times
        at = stamp(x) if TS.search(x) else at
        m = re.search(r'recovery: phase (\w+)', x)
        if m:
            out['phases'][m.group(1)] = at
        m = re.search(r'recovery: fragments checked=(\d+) dropped=(\d+)', x)
        if m:
            out['checked'], out['dropped'] = int(m.group(1)), int(m.group(2))
        out['waits'] += 'recovery: waiting:' in x
        if 'recovery FAILED' in x:
            raise AssertionError(x[:600])
        m = re.search(r'recovery: verified in (\d+) ms.*refs checked=(\d+) missing=(\d+)', x)
        if m:
            out.update(fence=at, verified_ms=int(m.group(1)), refs=int(m.group(2)), missing=int(m.group(3)))
    return out


def degraded(k, c):
    out = k.mgmt(c.env, 'status', c.ep(1))[1]
    m = re.search(r'^Degraded chunks: (\d+) .*?rebuilt=(\d+) retired=(\d+) failures=(\d+)', out, re.M)
    return None if not m else [int(x) for x in m.groups()]


def settle(k, c, victims):
    """Every restarted member finished its rebuild step, no chunk is degraded, all voters."""
    end = time.monotonic() + 900
    while True:
        done = all('recovery: rebuild complete' in last_start(c, v) for v in victims)
        d = degraded(k, c)
        if done and d and d[0] == 0:
            break
        assert time.monotonic() < end, ('never settled', done, d)
        time.sleep(0.5)
    c.wait_voters((1, 2, 3), VOTERS)


def kill_restart(k, c, victims, down_s, quota, res):
    """SIGKILL, the outage, start again; returns the moment every member answers (CLOCK_MONOTONIC)."""
    kill = time.monotonic()
    for i in victims:
        c.stop(i, signal.SIGKILL)
    time.sleep(max(0.0, kill + down_s - time.monotonic()))  # the length of the outage
    restart = time.monotonic()
    for i in victims:
        c.start(i, join=1, quota=quota)
    end = restart + 120
    while not all(k.mgmt(c.env, 'raft-status', c.ep(i))[0] == 0 for i in (1, 2, 3)):
        assert time.monotonic() < end, 'a member never answered'
        c.check_alive()
        time.sleep(0.05)
    t0 = time.monotonic()
    res.update(down_s=round(restart - kill, 3), answer_after_restart_s=round(t0 - restart, 3), t0_wall=time.time())
    return t0


def store_size(path):
    files = size = 0
    for top, _, names in os.walk(path / 'data' / 'exports'):
        for n in names:
            files += 1
            size += os.stat(os.path.join(top, n)).st_blocks * 512
    return {'files': files, 'bytes': size}


def data_run(k, c, a, w, victims, down_s, quota, res):
    t0 = kill_restart(k, c, victims, down_s, quota, res)
    stop = c.dir / ('stop-%s' % res['n'])
    w.send('series', t0, str(stop), 0)
    end = t0 + 3600
    while True:
        rec = {v: recovery(last_start(c, v)) for v in victims}
        if all('fence' in x for x in rec.values()):
            break
        assert time.monotonic() < end, 'no fence after an hour'
        c.check_alive()
        time.sleep(0.5)
    time.sleep(5)  # files after the last fence, for the series to show success again
    stop.touch()
    got = w.answer()
    res['recovery'] = {v: dict(x, phases={p: round(t - res['t0_wall'], 3) for p, t in x['phases'].items()},
                               fence=round(x['fence'] - res['t0_wall'], 3)) for v, x in rec.items()}
    assert not got['stuck'], ('calls still blocked after 120 s', got['stuck'])
    recs = got['files']
    other = k.Mount(c, 1, 'mntc%s' % res['n'])
    seed = res['seed']
    r.SIZE = SMALL
    for x in recs:
        x['failed'] = r.failed(x)
        x['stored'] = r.look(other.path / x['name'], r.content(seed, x['name']))
    w.send('retry', t0)
    retried = w.answer()
    for x in recs:
        if x['failed']:
            x.update(retried.get(x['name'], {}))
            x['stored_after_retry'] = r.look(other.path / x['name'], r.content(seed, x['name']))
    other.close()
    w.send('unlink', [x['name'] for x in recs])
    w.answer()
    bad = [x for x in recs if x['failed']]
    first = [next(call for call in x['calls'] if call[1] != 'ok' or (call[0] == 'write' and call[2] != SMALL))
             for x in bad]
    res.update(files=len(recs), failed=len(bad),
               failed_calls=sorted({'%s %s' % (f[0], f[1]) for f in first}),
               last_failed_returned_s=max((f[3][1] for f in first), default=None),
               longest_fsync_s=max((call[3][1] - call[3][0] for x in recs for call in x['calls']
                                    if call[0] == 'fsync'), default=None),
               longest_call_s=max(call[3][1] - call[3][0] for x in recs for call in x['calls']),
               failed_after_fence=sum(f[3][1] > max(v['fence'] for v in res['recovery'].values()) for f in first),
               stored_not_equal=[(x['name'], x['stored']) for x in recs if x['stored'] != 'equal'][:20],
               retry=sorted({'%s %s' % (x.get('retry_fsync', ['no descriptor'])[0], x.get('stored_after_retry'))
                             for x in bad}),
               records=recs)
    settle(k, c, victims)


def cluster(k, tree, env, quota):
    work = Path(tempfile.mkdtemp(prefix='efs-window-', dir=os.environ.get('TMPDIR')))
    k.PORTS = iter(range(k.LOW, k.HIGH + 1))
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        c.start(1, quota=quota)
        for i in (2, 3):
            c.start(i, join=1, quota=quota)
        c.wait_voters((1, 2, 3), VOTERS)
    except BaseException:
        c.stop_all()
        raise
    return work, c


def finish(c, work, out):
    c.stop_all()
    keep = out / 'logs'
    keep.mkdir(exist_ok=True)
    for f in list(c.mount_logs) + sorted(c.dir.glob('n*.log')):
        shutil.copy(f, keep / (work.name + '-' + f.name))
    assert subprocess.run(os.environ.get('EFS_RUN_RM', 'rm -rf') + ' "%s"' % work, shell=True,
                          stdout=subprocess.DEVNULL).returncode == 0


def fill_cluster(mnt, gib):
    """Twice <gib> of random data in files of at most 1 GiB, WRITERS at a time."""
    left, n, running = (2 * gib) << 30, 0, []
    while left or running:
        while left and len(running) < WRITERS:
            size = min(1 << 30, left)
            left -= size
            running.append(subprocess.Popen([sys.executable, __file__, 'fill', str(mnt / ('fill%04d' % n)),
                                             str(size)]))
            n += 1
        running[0].wait()
        for p in [p for p in running if p.poll() is not None]:
            assert p.returncode == 0, 'a fill writer failed'
            running.remove(p)


def data(k, tree, out, env, gib, two, one):
    quota = '%dG' % (2 * gib + 8)
    down_s = float(os.environ.get('EFS_DOWN_S', '10'))
    result = {'gib_per_member': gib, 'runs': []}
    save = lambda: (out / 'result.json').write_text(json.dumps(result, indent=1))
    work, c = cluster(k, tree, env, quota)
    try:
        a = k.Mount(c, 1, 'mnta')
        start = time.monotonic()
        fill_cluster(a.path, gib)
        result.update(fill_s=round(time.monotonic() - start, 1), logical_bytes=(2 * gib) << 30,
                      stores={i: store_size(c.dir / ('n%d' % i)) for i in (1, 2, 3)})
        print('filled', result['fill_s'], 's', result['stores'], flush=True)
        save()
        seed = os.urandom(8).hex()
        w = Worker(a.path, seed, SMALL)
        try:
            for n in range(1, two + one + 1):
                victims = (2, 3) if n <= two else (2 + (n - two - 1) % 2,)
                res = {'n': n, 'kill': victims, 'verdict': 'NOTRUN', 'seed': seed}
                result['runs'].append(res)
                try:
                    data_run(k, c, a, w, victims, down_s, quota, res)
                    res['verdict'] = 'RUN'
                except Exception as e:
                    res['error'] = repr(e)[-3000:]
                save()
                print('run', n, res['verdict'], 'kill', victims, 'fence', [v['fence'] for v in
                      res.get('recovery', {}).values()], 'last EIO', res.get('last_failed_returned_s'), 'failed',
                      res.get('failed'), 'of', res.get('files'), res.get('failed_calls'), 'after fence',
                      res.get('failed_after_fence'), 'longest', res.get('longest_call_s'), 'bad stored',
                      len(res.get('stored_not_equal', [])), res.get('retry'), res.get('error', ''), flush=True)
                if res['verdict'] != 'RUN':
                    break  # the cluster's state is unknown; keep its logs
        finally:
            w.close()
    finally:
        finish(c, work, out)
    print('DONE', sum(x['verdict'] == 'RUN' for x in result['runs']), 'of', two + one, 'runs completed')


def rebuild_run(k, c, victim, down_s, res):
    other = 5 - victim  # 2 <-> 3; the mounts are on member 1
    a = k.Mount(c, 1, 'mnta')
    w = Worker(a.path, res['seed'], r.SIZE)
    try:
        w.send('series', time.monotonic(), '', 1)
        assert not r.failed(w.answer()['files'][0])
        w.send('unlink', ['s00000'])
        w.answer()
        t0 = kill_restart(k, c, (victim,), down_s, '1G', res)
        polls = []

        def poll():  # while the four files are written, and after
            while time.monotonic() < t0 + 180:
                d = degraded(k, c)
                polls.append([round(time.monotonic() - t0, 3)] + (d or [None]))
                if d and d[0] == 0 and time.monotonic() > t0 + 10:
                    return
                time.sleep(0.2)

        watch = threading.Thread(target=poll, daemon=True)
        watch.start()
        w.send('series', t0, '', 4)
        got = w.answer()
        assert not got['stuck']
        res['files'] = got['files']
        res['failed'] = sum(r.failed(x) for x in got['files'])
        watch.join(200)
        res['polls'] = polls
        log = [x for x in a.text().splitlines() if TS.match(x) and stamp(x) >= res['t0_wall'] - 0.001]
        res['skip_lines'] = [x[:300] for x in log if 'degraded acknowledgement' in x]
        res['fsync_marked'] = [x[:300] for x in log if 'marked degraded' in x]
        res['recovery'] = recovery(last_start(c, victim))
        assert polls and polls[-1][1] == 0, ('still degraded', polls[-3:])
        c.stop(other, signal.SIGKILL)
        fresh = k.Mount(c, 1, 'mntc')
        res['read_with_other_down'] = {x['name']: r.look(fresh.path / x['name'], r.content(res['seed'], x['name']))
                                       for x in got['files']}
        res['other_killed'] = other
    finally:
        w.close()


def rebuild(k, tree, out, env, runs):
    down_s = float(os.environ.get('EFS_DOWN_S', '10'))
    all_runs = []
    for n in range(1, runs + 1):
        work, c = cluster(k, tree, env, '1G')
        victim = 2 + (n - 1) % 2
        res = {'n': n, 'victim': victim, 'verdict': 'NOTRUN', 'seed': os.urandom(8).hex()}
        try:
            rebuild_run(k, c, victim, down_s, res)
            res['verdict'] = 'RUN'
        except Exception as e:
            res['error'] = repr(e)[-3000:]
        finally:
            keep = out / ('run-%d' % n)
            keep.mkdir()
            finish(c, work, keep)
        all_runs.append(res)
        (out / 'result.json').write_text(json.dumps(all_runs, indent=1))
        seen = [p for p in res.get('polls', []) if p[1]]
        print('run', n, res['verdict'], 'victim', victim, 'skips', len(res.get('skip_lines', [])), 'fsync-marked',
              len(res.get('fsync_marked', [])), 'max degraded', max((p[1] for p in seen), default=0), 'zero at',
              res.get('polls', [[None]])[-1][0], 'last poll', res.get('polls', [[]])[-1:], 'read',
              sorted(set(res.get('read_with_other_down', {}).values())), res.get('error', ''), flush=True)
    print('DONE', sum(x['verdict'] == 'RUN' for x in all_runs), 'of', runs, 'runs completed')


def span(xs):
    xs = sorted(x for x in xs if x is not None)
    return 'none' if not xs else '%.2f / %.2f / %.2f' % (xs[0], xs[len(xs) // 2], xs[-1])


def by_first_fence(run):
    """Of a two-member run: successful files started before the first fence, successful files started between the first
    and the last fence, failed files whose last call returned after the first."""
    fences = [v['fence'] for v in run['recovery'].values()]
    good = [x['calls'][0][3][0] for x in run['records'] if not x['failed']]
    return (sum(s < min(fences) for s in good), sum(min(fences) <= s < max(fences) for s in good),
            sum(x['calls'][-1][3][1] > min(fences) for x in run['records'] if x['failed']))


def report_data(d, result):
    print('## %s: %d GiB per member asked; stores %s; filled in %s s' %
          (d.name, result['gib_per_member'], result.get('stores'), result.get('fill_s')))
    for x in result['runs']:
        if x['verdict'] != 'RUN':
            print('NOTRUN run', x['n'], x.get('error', '')[:400])
    for count in (2, 1):
        runs = [x for x in result['runs'] if x['verdict'] == 'RUN' and len(x['kill']) == count]
        if not runs:
            continue
        rec = [v for x in runs for v in x['recovery'].values()]
        print('%d member(s) killed, %d runs (min / median / max, seconds)' % (count, len(runs)))
        print('  runs with a failed call: %d; failed files %d of %d; kinds %s' %
              (sum(bool(x['failed']) for x in runs), sum(x['failed'] for x in runs), sum(x['files'] for x in runs),
               sorted({k for x in runs for k in x['failed_calls']})))
        print('  last failed call returned after "all three answer":', span([x['last_failed_returned_s'] for x in runs]))
        print('  last fence cleared after "all three answer":     ',
              span([max(v['fence'] for v in x['recovery'].values()) for x in runs]))
        if count == 2:
            print('  first fence cleared after "all three answer":    ',
                  span([min(v['fence'] for v in x['recovery'].values()) for x in runs]))
            early, between, late, with_between = 0, 0, 0, 0
            for x in runs:
                a, b, c = by_first_fence(x)
                early, between, late, with_between = early + a, between + b, late + c, with_between + bool(b)
            print('  files that succeeded, started before the first fence: %d; between the two fences: %d (in %d runs); '
                  'failed calls returned after the first fence: %d' % (early, between, with_between, late))
        print('  "all three answer" after the restart:             ', span([x['answer_after_restart_s'] for x in runs]))
        print('  one member, recovery verified:', span([v['verified_ms'] / 1000 for v in rec]),
              '| fragments phase', span([v['phases']['raft'] - v['phases']['fragments'] for v in rec]),
              '| metadata phase', span([v['phases']['fence'] - v['phases']['metadata'] for v in rec]),
              '| raft + tickets', span([v['phases']['metadata'] - v['phases']['raft'] for v in rec]))
        print('  fragments checked per member:', span([v['checked'] for v in rec]), '| refs checked',
              span([v['refs'] for v in rec]), '| dropped', sum(v['dropped'] for v in rec), 'missing',
              sum(v['missing'] for v in rec))
        print('  failed calls returned after the last fence: %d; longest single call %s' %
              (sum(x['failed_after_fence'] for x in runs), span([x['longest_call_s'] for x in runs])))
        print('  files another mount did not read equal: %d; retries (result, content): %s' %
              (sum(len(x['stored_not_equal']) for x in runs), sorted({k for x in runs for k in x['retry']})))


def report_rebuild(d, runs):
    done = [x for x in runs if x['verdict'] == 'RUN']
    print('## %s: %d of %d runs completed' % (d.name, len(done), len(runs)))
    for x in runs:
        if x['verdict'] != 'RUN':
            print('NOTRUN run', x['n'], x.get('error', '')[:600])
    for label, group in (('a PUT left the member out', [x for x in done if x['skip_lines']]),
                         ('no PUT left it out, fsync marked', [x for x in done if not x['skip_lines'] and
                                                               x['fsync_marked']]),
                         ('neither', [x for x in done if not x['skip_lines'] and not x['fsync_marked']])):
        if not group:
            continue
        peak = [max((p[1] or 0 for p in x['polls']), default=0) for x in group]
        zero = []
        for x in group:
            high = [i for i, p in enumerate(x['polls']) if p[1]]
            zero.append(next((p[0] for p in x['polls'][high[-1] + 1:] if p[1] == 0), None) if high else None)
        print('%s: %d runs; failed calls %d; highest degraded count seen %s; count back to 0 at s after "all answer" '
              '%s; runs where a count above 0 was never seen: %d' %
              (label, len(group), sum(x['failed'] for x in group), span(peak), span(zero), peak.count(0)))
        print('  rebuilt / retired / failures at the last poll: %s' %
              sorted({tuple(x['polls'][-1][2:]) for x in group}))
        print('  read by a new mount with the other member killed: %s' %
              sorted({v for x in group for v in x['read_with_other_down'].values()}))


def selftest():
    text = ('1970-01-01T00:00:01.000Z recovery: phase fragments\n'
            '1970-01-01T00:00:02.000Z recovery: fragments checked=8 dropped=0 (0 bytes) foreign=0\n'
            '1970-01-01T00:00:03.500Z recovery: verified in 2500 ms; fence cleared, COMMIT allowed: files checked=8 '
            'dropped=0 refs checked=24 missing=0 marked=0\n')
    got = recovery(text)
    assert got['phases'] == {'fragments': 1.0} and got['checked'] == 8 and got['fence'] == 3.5 and got['refs'] == 24
    assert 'fence' not in recovery(text[:60])
    split = '1970-01-01T00:00:04.000Z 1970-01-01T00:00:04.000Z efsd\nrecovery: phase raft\n'
    assert recovery(split)['phases'] == {'raft': 4.0}
    rec = lambda start, end, bad: {'failed': bad, 'calls': [['open', 'ok', None, [start, end]]]}
    run = {'recovery': {2: {'fence': 5.0}, 3: {'fence': 7.0}},
           'records': [rec(1, 1.1, True), rec(4.9, 5.1, True), rec(6, 6.1, False), rec(8, 8.1, False)]}
    assert by_first_fence(run) == (0, 1, 1)


def main():
    mode, args = sys.argv[1], sys.argv[2:]
    if mode == 'worker':
        return worker(*args)
    if mode == 'fill':
        return fill(*args)
    selftest()
    if mode == 'report':
        for a in args:
            result = json.loads((Path(a) / 'result.json').read_text())
            (report_data if isinstance(result, dict) else report_rebuild)(Path(a), result)
        return
    tree, out = Path(args[0]).resolve(), Path(args[1]).resolve()
    assert mode in ('data', 'rebuild') and 'EFS_EVIDENCE_PORTS' in os.environ
    sys.path.insert(0, str(tree / 'tests'))
    import k33_daemons as k
    k.EFSD = tree / 'efsd'  # the product daemon, not the tests' fault-hook build
    assert k.fuse_ok(), 'FUSE unavailable'
    out.mkdir(parents=True)
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    (data(k, tree, out, env, *map(int, args[2:5])) if mode == 'data' else
     rebuild(k, tree, out, env, int(args[2])))


if __name__ == '__main__':
    main()
