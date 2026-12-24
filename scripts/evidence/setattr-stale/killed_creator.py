#!/usr/bin/env python3
"""Fable's form of the setattr cell: a file created and written by mount A, then A's efs-fuse killed (or left alive),
probed from mount B for two minutes, once a second.

Arms (each on a fresh three-member cluster):
  killed-setattr  A creates the file, writes it without fsync or close, then A's efs-fuse is killed with SIGKILL.
                  B runs stat, chmod, utimensat, chown, truncate once a second. Nothing else asks for the rights.
  killed-open     as killed-setattr, but B also runs open(O_RDWR) then close each second.
  alive-setattr   as killed-setattr, but A's efs-fuse stays alive and idle, the creator still holding the file open.

Each second: the rights row on all three members (efs-mgmt raft-rights-holder), then each call's return, errno and
the time it took, and whether the target attribute changed. A call that waits (the harness budget is 30 s) does not
hold the next second: each call runs in its own thread, and a call still blocked after the drain is counted as such.

Run on a mount host from a built tree:
  EFS_STORE_ROOT=/data1/NN/<run>/store TMPDIR=/tmp/efs/mounts/<run> EFS_EVIDENCE_PORTS=21000-21999 \
      python3 scripts/evidence/setattr-stale/killed_creator.py <run>
"""
import errno
import os
import signal
import subprocess
import sys
import threading
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tests'))
import k33_daemons as k  # noqa: E402

PROBE_SECONDS = 120
ARMS = [('killed-setattr', True, False), ('killed-open', True, True), ('alive-setattr', False, False)]

CREATOR = r'''
import os, sys, time
fd = os.open(sys.argv[1], os.O_CREAT | os.O_RDWR, 0o644)
os.pwrite(fd, b"x" * 65536, 0)
print("ready", flush=True)
time.sleep(100000)
'''


def name(e):
    return errno.errorcode.get(e, str(e)) if e else 'OK'


def start_members(work):
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    return c


def holder_row(c, ino):
    out = []
    for i in (1, 2, 3):
        r = subprocess.run([str(k.MGMT), 'raft-rights-holder', c.ep(i), str(ino)], capture_output=True, text=True)
        out.append(f'm{i}: ' + ' '.join((r.stdout + r.stderr).split())[:160])
    return ' | '.join(out)


def timed(fn):
    try:
        fn()
        return 0
    except OSError as x:
        return x.errno


def probe_calls(path_b, sec, with_open, mode_value):
    calls = [
        ('stat', lambda: os.stat(path_b), None),
        ('chmod', lambda: os.chmod(path_b, mode_value), lambda: (os.stat(path_b).st_mode & 0o7777) == mode_value),
        ('utimensat', lambda: os.utime(path_b, (1600000000 + sec, 1600000000 + sec)),
         lambda: int(os.stat(path_b).st_mtime) == 1600000000 + sec),
        ('chown', lambda: os.chown(path_b, -1, os.getgid()), None),
        ('truncate', lambda: os.truncate(path_b, 4096 * (1 + sec % 4)), lambda: os.stat(path_b).st_size == 4096 * (1 + sec % 4)),
    ]
    if with_open:
        def op_open():
            fd = os.open(path_b, os.O_RDWR)
            os.close(fd)
        calls.append(('open', op_open, None))
    return calls


def run_arm(c, path_a, path_b, arm, kill, with_open, a, sink):
    creator = subprocess.Popen([sys.executable, '-c', CREATOR, str(path_a)], stdout=subprocess.PIPE, text=True)
    try:
        assert creator.stdout.readline().strip() == 'ready', 'creator on mount A did not come ready'
        ino = path_a.stat().st_ino
        sink(f'{arm} created ino={ino}; A writes 64 KiB, no fsync, no close')
        sink(f'{arm} row before kill: {holder_row(c, ino)}')
        if kill:
            a.closing = True  # the harness watchdog takes this death as the test's own (not an unexpected death)
            a.p.send_signal(signal.SIGKILL)
            a.p.wait()
            sink(f'{arm} killed efs-fuse of mount A (pid {a.p.pid}, SIGKILL)')

        results = []  # (op, sec, rc, dt, changed)
        lock = threading.Lock()
        threads = []

        def run_one(op, fn, effect, sec):
            t0 = time.time()
            rc = timed(fn)
            changed = None
            if rc == 0 and effect is not None:
                try:
                    changed = effect()
                except OSError as x:
                    changed = f'stat errno {name(x.errno)}'
            dt = time.time() - t0
            with lock:
                results.append((op, sec, rc, dt, changed))
            sink(f'{arm} t={sec:3d} {op:<9} rc={name(rc):<7} dt={dt:6.2f}s' + (f' changed={changed}' if changed is not None else ''))

        for sec in range(PROBE_SECONDS):
            start = time.time()
            sink(f'{arm} t={sec:3d} row: {holder_row(c, ino)}')
            for op, fn, effect in probe_calls(path_b, sec, with_open, 0o640 if sec % 2 else 0o600):
                t = threading.Thread(target=run_one, args=(op, fn, effect, sec), daemon=True)
                t.start()
                threads.append(t)
            time.sleep(max(0.0, 1.0 - (time.time() - start)))
        drain_end = time.time() + 60  # one bound for all calls: a call can take minutes, the drain must not add up
        for t in threads:
            t.join(timeout=max(0.0, drain_end - time.time()))
        with lock:
            done = list(results)
        stats, first_ok = {}, {}
        for op, sec, rc, dt, changed in sorted(done, key=lambda r: (r[0], r[1])):
            s = stats.setdefault(op, Counter())
            s['calls'] += 1
            s[f'errno {name(rc)}'] += 1
            if changed is not None:
                s[f'attr changed {changed}'] += 1
            s['max s'] = max(s['max s'], round(dt, 2))
            if rc == 0 and op not in first_ok:
                first_ok[op] = sec
        for op in stats:
            sink(f'{arm} summary {op}: ' + ', '.join(f'{k2}={v}' for k2, v in sorted(stats[op].items(), key=str)))
            sink(f'{arm} summary {op}: first success at t={first_ok.get(op, "never")}')
        sink(f'{arm} calls still blocked after the 60 s drain: {sum(1 for t in threads if t.is_alive())} of {len(threads)}')
        sink(f'{arm} row at end: {holder_row(c, ino)}')
    finally:
        creator.kill()
        creator.wait()


def main(run):
    store = Path(os.environ['EFS_STORE_ROOT'])
    mounts_root = Path(os.environ['TMPDIR'])
    if not os.access(store.parent, os.W_OK):
        sys.exit(f'{store.parent} is not writable: stop and report the path')
    store.mkdir(parents=True, exist_ok=True)
    mounts_root.mkdir(parents=True, exist_ok=True)

    def sink(line):
        print(line, flush=True)

    only = os.environ.get('ARMS_ONLY')  # comma list of arm names; unset runs all three
    for arm, kill, with_open in ARMS:
        if only and arm not in only.split(','):
            continue
        work = Path('/tmp/efs/runs') / f'{run}-{arm}'
        work.mkdir(parents=True, exist_ok=True)
        c = start_members(work)
        a = b = None
        try:
            a = k.Mount(c, 1, 'a')
            b = k.Mount(c, 2, 'b')
            path_a, path_b = a.path / 'f', b.path / 'f'
            run_arm(c, path_a, path_b, arm, kill, with_open, a, sink)
        finally:
            for m in (b, a):
                if m is not None:
                    try:
                        m.close()
                    except Exception as x:  # a killed mount may refuse a clean close
                        sink(f'{arm} close of mount {m.path} raised {x!r}')
            c.stop_all()
        sink(f'{arm} done')


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'killed-cell')
