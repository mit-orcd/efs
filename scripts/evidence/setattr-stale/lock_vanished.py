#!/usr/bin/env python3
"""Lock arm 4 in fable's form: a client parked on F_SETLKW vanishes without WAIT_CANCEL.

  1. Holder H on mount B takes an exclusive lock on the file (lockf LOCK_EX).
  2. Waiter W on mount A blocks on the same range (lockf LOCK_EX), and is parked at the server.
  3. A's efs-fuse is SIGKILLed while W is parked (no WAIT_CANCEL is sent). Its own flag: the harness is told so.
  4. H unlocks. The grant goes to W's queued request, a client that is gone.
  5. A probe on mount B, lockf LOCK_EX|LOCK_NB, is tried once a second and reports EAGAIN until A's session is fenced,
     then succeeds. Each attempt prints its time and errno; the moment of success is the fence time.

Run on a mount host from a built tree:
  EFS_STORE_ROOT=/data1/NN/<run>/store TMPDIR=/tmp/efs/mounts/<run> EFS_EVIDENCE_PORTS=21000-21999 \
      python3 scripts/evidence/setattr-stale/lock_vanished.py <run>
"""
import errno
import fcntl
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tests'))
import k33_daemons as k  # noqa: E402

PROBE_SECONDS = 300

HOLDER = r'''
import fcntl, os, sys
fd = os.open(sys.argv[1], os.O_RDWR)
fcntl.lockf(fd, fcntl.LOCK_EX)
print("held", flush=True)
sys.stdin.readline()
fcntl.lockf(fd, fcntl.LOCK_UN)
print("unlocked", flush=True)
'''

WAITER = r'''
import fcntl, os, sys
fd = os.open(sys.argv[1], os.O_RDWR)
print("ready", flush=True)
fcntl.lockf(fd, fcntl.LOCK_EX)
print("granted", flush=True)
time.sleep(100000)
'''.replace('import fcntl, os, sys', 'import fcntl, os, sys, time')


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


def main(run):
    store = Path(os.environ['EFS_STORE_ROOT'])
    mounts_root = Path(os.environ['TMPDIR'])
    if not os.access(store.parent, os.W_OK):
        sys.exit(f'{store.parent} is not writable: stop and report the path')
    store.mkdir(parents=True, exist_ok=True)
    mounts_root.mkdir(parents=True, exist_ok=True)
    work = Path('/tmp/efs/runs') / run
    work.mkdir(parents=True, exist_ok=True)

    def sink(line):
        print(line, flush=True)

    c = start_members(work)
    a = b = None
    procs = []
    try:
        a = k.Mount(c, 1, 'a')
        b = k.Mount(c, 2, 'b')
        path_a, path_b = a.path / 'f', b.path / 'f'
        path_a.write_bytes(b'x' * 4096)
        holder = subprocess.Popen([sys.executable, '-c', HOLDER, str(path_b)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True)
        procs.append(holder)
        assert holder.stdout.readline().strip() == 'held', 'holder on B did not take the lock'
        sink('H (mount B) holds LOCK_EX')
        waiter = subprocess.Popen([sys.executable, '-c', WAITER, str(path_a)], stdout=subprocess.PIPE, text=True)
        procs.append(waiter)
        assert waiter.stdout.readline().strip() == 'ready'
        time.sleep(3)
        sink('W (mount A) is blocked in F_SETLKW, parked at the server (3 s given to park)')
        a.closing = True  # the harness watchdog takes this death as the test's own
        a.p.send_signal(signal.SIGKILL)
        a.p.wait()
        sink(f'A efs-fuse SIGKILLed (pid {a.p.pid}); no WAIT_CANCEL sent by W, W is gone with its mount')
        t_unlock = time.time()
        holder.stdin.write('go\n')
        holder.stdin.flush()
        assert holder.stdout.readline().strip() == 'unlocked'
        sink(f'H unlocked at t=0; the grant now goes to W\'s queued request')
        probe = None
        for sec in range(PROBE_SECONDS):
            fd = os.open(path_b, os.O_RDWR)
            try:
                fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                rc = 0
                fcntl.lockf(fd, fcntl.LOCK_UN)
            except OSError as x:
                rc = x.errno
            finally:
                os.close(fd)
            sink(f't={time.time() - t_unlock:7.1f}s probe LOCK_EX|LOCK_NB from B: {name(rc)}')
            if rc == 0:
                probe = time.time() - t_unlock
                break
            time.sleep(1.0)
        sink(f'B probe first succeeded at t={probe:.1f}s' if probe is not None
             else f'B probe never succeeded in {PROBE_SECONDS} s')
    finally:
        for p in procs:
            p.kill()
            p.wait()
        for m in (b, a):
            if m is not None:
                try:
                    m.close()
                except Exception as x:
                    sink(f'close of {m.path} raised {x!r}')
        c.stop_all()
    sink('done')


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'lock-cell')
