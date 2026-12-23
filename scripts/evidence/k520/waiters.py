#!/usr/bin/env python3
"""K520: how many processes of ONE mount can wait for a lock another mount holds, and what else that mount then does.

Run from the root of a built tree (make all tests/faults/efsd), stores under EFS_STORE_ROOT:
    python3 -u scripts/evidence/k520/waiters.py [--rounds 3]
Three private members, mount 'w' (member 1) for the waiters, mount 'h' (member 2) for the holder. Per case N processes
on 'w' take flock(LOCK_EX) or fcntl(F_SETLKW) on file x while 'h' holds it; after 3 s 'h' releases; each keeps it 10 ms.
Case B adds, while 16 wait on x, one request for the free file y. While they wait, stat(), open() and a 4 KiB
write()+fsync() are timed from other processes on 'w'. Prints one JSON line per case and a summary.
"""
import argparse, errno, fcntl, json, os, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, 'tests')
import k33_daemons as k  # noqa: E402

LOCKS = {'flock': fcntl.flock, 'fcntl': fcntl.lockf}   # lockf(LOCK_EX) is fcntl(F_SETLKW)
BOUND = 90.0

WAITER = r'''
import fcntl, json, os, sys, time
kind, path, hold = sys.argv[1], sys.argv[2], float(sys.argv[3])
fd = os.open(path, os.O_RDWR)
f = fcntl.flock if kind == 'flock' else fcntl.lockf
print('ready', flush=True)
t = time.monotonic()
try:
    f(fd, fcntl.LOCK_EX); err = 0
except OSError as e:
    err = e.errno
got = time.monotonic()
if not err:
    time.sleep(hold); f(fd, fcntl.LOCK_UN)
print(json.dumps({'rc': -1 if err else 0, 'errno': err, 's': round(got - t, 3), 'at': got}), flush=True)
'''

PROBE = r'''
import os, sys, time
op, path = sys.argv[1], sys.argv[2]
t = time.monotonic()
if op == 'stat':
    os.stat(path)
elif op == 'open':
    os.close(os.open(path, os.O_RDONLY))
else:
    fd = os.open(path, os.O_WRONLY); os.pwrite(fd, b'p' * 4096, 0); os.fsync(fd); os.close(fd)
print(round(time.monotonic() - t, 4))
'''


def spawn(code, *args, **kw):
    return subprocess.Popen([sys.executable, '-c', code, *map(str, args)], stdout=subprocess.PIPE, text=True, **kw)


def finish(p, bound):
    try:
        p.wait(timeout=bound)   # the output is a few short lines: it fits the pipe
    except subprocess.TimeoutExpired:
        p.kill()
        return f'no return in {bound:.0f} s'
    out = p.stdout.read().strip().splitlines()
    return out[-1] if out else f'exit {p.returncode}'


def probes(w):
    out = {}
    for op, name in (('stat', 'other'), ('open', 'other'), ('write_fsync', 'other')):
        r = finish(spawn(PROBE, op, w / name), 20)
        try:
            out[op] = float(r)
        except ValueError:
            out[op] = r
    return out


def case(w, h, kind, n, free_file):
    holder = spawn(r'''
import fcntl, os, sys
f = fcntl.flock if sys.argv[1] == 'flock' else fcntl.lockf
fd = os.open(sys.argv[2], os.O_RDWR); f(fd, fcntl.LOCK_EX); print('held', flush=True); sys.stdin.readline()
f(fd, fcntl.LOCK_UN); print('released', flush=True)
''', kind, h / 'x', stdin=subprocess.PIPE)
    assert holder.stdout.readline().strip() == 'held'
    ps = []
    for _ in range(n):
        p = spawn(WAITER, kind, w / 'x', 0.01)
        assert p.stdout.readline().strip() == 'ready'
        ps.append(p)
    start = time.monotonic()
    time.sleep(1.0)
    res = {'kind': kind, 'case': 'B' if free_file else 'A', 'n': n}
    res['early_fail'] = sum(p.poll() is not None for p in ps)
    if free_file:
        res['free_y'] = finish(_after_ready(kind, w / 'y'), 30)
    res['probes'] = probes(w)
    time.sleep(max(0, 3.0 - (time.monotonic() - start)))
    released = time.monotonic()
    holder.stdin.write('\n'); holder.stdin.flush()
    finish(holder, 30)
    got = []
    for p in ps:
        r = finish(p, max(1.0, BOUND - (time.monotonic() - released)))
        try:
            r = json.loads(r)
            r['after_release_s'] = round(r.pop('at') - released, 3)
        except ValueError:
            r = {'rc': None, 'note': r}
        got.append(r)
    res['granted'] = sum(r['rc'] == 0 for r in got)
    res['failed'] = {}
    for r in got:
        if r['rc'] != 0:
            key = errno.errorcode.get(r.get('errno'), r.get('note'))
            res['failed'][key] = res['failed'].get(key, 0) + 1
    res['waiters'] = got
    return res


def _after_ready(kind, path):
    p = spawn(WAITER, kind, path, 0.0)
    p.stdout.readline()
    return p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--rounds', type=int, default=3)
    a = ap.parse_args()
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    work = Path(tempfile.mkdtemp(prefix='efs-k520-', dir=os.environ['TMPDIR']))
    c = k.Cluster(work, 'k520', [1, 2, 3], env)
    rows = []
    try:
        for n in (1, 2, 3):
            c.start(n, join=None if n == 1 else 1)
        c.wait_members([1, 2, 3], 3)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        mw, mh = k.Mount(c, 1, 'w'), k.Mount(c, 2, 'h')
        w, h = Path(mw.path), Path(mh.path)
        for name in ('x', 'y', 'other'):
            (w / name).write_bytes(b'0' * 4096)
        print(json.dumps({'idle_probes': probes(w)}), flush=True)
        for rnd in range(1, a.rounds + 1):
            for kind in LOCKS:
                for n, free in ((15, False), (16, False), (17, False), (32, False), (33, False), (40, False), (16, True)):
                    r = case(w, h, kind, n, free)
                    r['round'] = rnd
                    rows.append(r)
                    print(json.dumps(r), flush=True)
    finally:
        c.stop_all()
    print('SUMMARY')
    for r in rows:
        print(f"round {r['round']} {r['case']} {r['kind']} n={r['n']}: granted {r['granted']}/{r['n']} failed {r['failed']} "
              f"early_fail {r['early_fail']} free_y {r.get('free_y', '-')} probes {r['probes']}")
    print('DONE')


if __name__ == '__main__':
    main()
