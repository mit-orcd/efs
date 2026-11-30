#!/usr/bin/env python3
"""read_cost.py [MIB]: what a read() costs on a file written by O_APPEND writers against a plain file (default 8 MiB;
a multiple of 4, so each of the 4 writers has whole 1 MiB appends).

Three members, member 1 leading both groups, TCP. Writer mount on member 1; every pass group gets a new reader mount on
member 2 ("peer"), and the 4 KiB group also runs on the writer mount ("writer", after the writer has read the whole file;
"writer-first" is a 4 KiB pass on the writer mount before it has read anything). Files: plain (one write, no O_APPEND),
app4k (4 threads, 4 KiB O_APPEND writes, fsync every 8, as tests/test_report_stepdown.py), app4k1 (one writer, 4 KiB
appends, fsync only at close), app1m (4 threads, 1 MiB appends). Each group reads the file front to back twice.

Prints one "K212 {json}" line a pass: calls, median and total time, bytes right, CPU of the reading efs-fuse and of each
member, and, with scripts/evidence/k212/trace.patch applied to the client, the counter changes of the pass. Run from the
root of a built tree. Nothing is started while a thread reads a mount.
"""
import json, os, struct, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount, fuse_ok, payload, place_leaders  # noqa: E402

k33_daemons.EFSD = k33_daemons.root / 'efsd'  # the production member, not the fault-hook build

MIB = 1 << 20
SIZE = (int(sys.argv[1]) if len(sys.argv) > 1 else 8) * MIB
assert SIZE and SIZE % (4 * MIB) == 0, 'MIB must be a multiple of 4'
NAMES = ('reads read_ns zero_copy pulls pull_ns jobs job_ns job_cpu_ns hits repaint_ns repaint_cpu_ns misses '
         'fetch_ns base base_ns spans span_bytes span_ns gets get_bytes get_ns decode_ns put_owned '
         'put_owned_spans').split()
NAMES += [f'gets_node{i}' for i in range(8)] + [f'get_ns_node{i}' for i in range(8)]
NAMES += [f'jobs_ndelta{i}' for i in range(9)]
NAMES += ['hits_changed', 'hits_failed']  # the order of enum in trace.patch
TICK = os.sysconf('SC_CLK_TCK')

assert fuse_ok(), 'NOTRUN: FUSE unavailable'
work = Path(tempfile.mkdtemp(prefix='efs-k212-', dir=os.environ.get('TMPDIR'))).resolve()
env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_K212'))}
env['EFS_TRANSPORT'] = 'tcp'
c = Cluster(work, 'k212', [1, 2, 3], env)


def cpu_s(pid):
    f = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
    return (int(f[11]) + int(f[12])) / TICK


def counters(path):
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None  # unpatched client
    return struct.unpack(f'<{len(NAMES)}Q', raw)


def append(path, record, count, writers, fsync_every):
    os.close(os.open(path, os.O_WRONLY | os.O_CREAT, 0o644))
    failed = []

    def one(w):
        try:
            fd = os.open(path, os.O_WRONLY | os.O_APPEND)
            for seq in range(count // writers):
                data = payload(f'{path.name}-{w}-{seq}', record)
                assert os.write(fd, data) == record
                if fsync_every and (seq + 1) % fsync_every == 0:
                    os.fsync(fd)
            os.close(fd)
        except BaseException as e:
            failed.append(repr(e))

    ts = [threading.Thread(target=one, args=(w,)) for w in range(writers)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert not failed, failed


def one_pass(path, step, want, mount, trace, got):
    pids = [mount.p.pid] + [c.procs[i].pid for i in (1, 2, 3)]
    fd = os.open(path, os.O_RDONLY)
    try:
        before, cpu0 = counters(trace), [cpu_s(p) for p in pids]
        took, t0 = [], time.monotonic()
        for at in range(0, SIZE, step):
            t = time.monotonic_ns()
            b = os.pread(fd, step, at)
            took.append(time.monotonic_ns() - t)
            got.append(b)
        total = time.monotonic() - t0
        after, cpu1 = counters(trace), [cpu_s(p) for p in pids]
    finally:
        os.close(fd)
    took.sort()
    out = dict(calls=len(took), median_us=round(took[len(took) // 2] / 1000, 1),
               p90_us=round(took[len(took) * 9 // 10] / 1000, 1), total_s=round(total, 3),
               bytes_right=None if want is None else b''.join(got) == want,
               cpu_s=dict(zip(('fuse', 'n1', 'n2', 'n3'), (round(b - a, 2) for a, b in zip(cpu0, cpu1)))))
    if before:
        out['trace'] = {n: b - a for n, a, b in zip(NAMES, before, after) if b != a}
    return out


try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_members([1, 2, 3], 3)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    place_leaders(c, 1)
    w = Mount(c, 1, 'w', env=dict(env, EFS_K212_TRACE=str(work / 'trace-w')))
    (w.path / 'plain').write_bytes(payload('plain', SIZE))
    append(w.path / 'app4k', 4096, SIZE // 4096, 4, 8)
    append(w.path / 'app4k1', 4096, SIZE // 4096, 1, 0)
    append(w.path / 'app1m', MIB, SIZE // MIB, 4, 0)
    now = counters(work / 'trace-w')
    if now:  # totals since the mount, not changes: which images the writer itself put in its read cache
        print('K212 writer-after-appends ' + json.dumps({n: v for n, v in zip(NAMES, now) if v}), flush=True)
    n = 0
    bad = []
    for name in ('plain', 'app4k', 'app4k1', 'app1m'):
        first = []
        early = one_pass(w.path / name, 4096, None, w, work / 'trace-w', first)
        want = (w.path / name).read_bytes()  # large reads; the 'writer' passes below start from this state
        assert len(want) == SIZE, (name, len(want))
        early['bytes_right'] = b''.join(first) == want
        if not early['bytes_right']:
            bad.append((name, 'writer-first', 4096, 1))
        print('K212 ' + json.dumps(dict(file=name, reader='writer-first', step=4096, pass_=1, **early)), flush=True)
        for who, step in (('peer', 4096), ('peer', 65536), ('peer', MIB), ('writer', 4096)):
            if who == 'peer':
                n += 1
                trace = work / f'trace-{n}'
                m = Mount(c, 2, f'r{n}', env=dict(env, EFS_K212_TRACE=str(trace)))
            else:
                m, trace = w, work / 'trace-w'
            for p in (1, 2):
                out = one_pass(m.path / name, step, want, m, trace, [])
                if not out['bytes_right']:
                    bad.append((name, who, step, p))
                print('K212 ' + json.dumps(dict(file=name, reader=who, step=step, pass_=p, **out)), flush=True)
            if who == 'peer':
                m.close()
    assert not bad, bad
    print('K212 read cost done')
finally:
    c.stop_all()
