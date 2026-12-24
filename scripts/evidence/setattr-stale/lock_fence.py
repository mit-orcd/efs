#!/usr/bin/env python3
"""Lock arm 4, with the operator's fence (fable's form, lead's order).

  1. Holder H on mount B takes LOCK_EX on f. The row's owner (A's client session) is read from raft-rights-holder.
  2. Waiter W on mount A blocks in lockf LOCK_EX, parked at the server. After 3 s, A's efs-fuse is SIGKILLed.
  3. H unlocks at t=0. Its grant goes to W's queued request, a client that is gone.
  4. At t=20: F_GETLK from B (owner pid and range, before the fence).
  5. B tries lockf LOCK_EX|LOCK_NB once a second for 20 s: refused while A's session is not fenced.
  6. The operator fences A's session: efs-mgmt raft-session MEMBER fence UUID. F_GETLK from B again.
  7. B tries once a second for 120 s more; the first second it succeeds is reported.

Single driver: one call at a time, no threads. Output lines carry the time from the unlock.

  EFS_STORE_ROOT=/data1/NN/<run>/store TMPDIR=/tmp/efs/mounts/<run> EFS_EVIDENCE_PORTS=21000-21999 \
      python3 scripts/evidence/setattr-stale/lock_fence.py <run>
"""
import errno
import fcntl
import os
import re
import signal
import struct
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tests'))
import k33_daemons as k  # noqa: E402

PRE_FENCE_SECONDS = 20
POST_FENCE_SECONDS = 120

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
import fcntl, os, sys, time
fd = os.open(sys.argv[1], os.O_RDWR)
print("ready", flush=True)
fcntl.lockf(fd, fcntl.LOCK_EX)
print("granted", flush=True)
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
    r = subprocess.run([str(k.MGMT), 'raft-rights-holder', c.ep(1), str(ino)], capture_output=True, text=True)
    return ' '.join((r.stdout + r.stderr).split())


def owner_uuid(row):
    m = re.search(r'owner uuid=([0-9a-f]{32})', row)
    return m.group(1) if m else None


def getlk(fd):
    """F_GETLK on the whole file: (type, pid, start, len) of the conflicting lock, or None if none."""
    lk = struct.pack('hhqqi', fcntl.F_WRLCK, 0, 0, 0, 0)
    out = fcntl.fcntl(fd, fcntl.F_GETLK, lk)
    t, _w, start, length, pid = struct.unpack('hhqqi', out)
    if t == fcntl.F_UNLCK:
        return None
    return {'type': 'F_WRLCK' if t == fcntl.F_WRLCK else 'F_RDLCK', 'pid': pid, 'start': start, 'len': length}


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
        ino = path_a.stat().st_ino
        holder = subprocess.Popen([sys.executable, '-c', HOLDER, str(path_b)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True)
        procs.append(holder)
        assert holder.stdout.readline().strip() == 'held', 'holder on B did not take the lock'
        sink('H (mount B) holds LOCK_EX')
        row = holder_row(c, ino)
        sink(f'rights row before the kill: {row[:200]}')
        m = re.search(r'session uuid=([0-9a-f]{32}) epoch=(\d+)', a.logp.read_text(errors='replace'))
        assert m, 'mount A log has no session line'
        uuid_a = m.group(1)
        sink(f'A session (from mount A\'s log, to be fenced): uuid={uuid_a} epoch={m.group(2)}')
        waiter = subprocess.Popen([sys.executable, '-c', WAITER, str(path_a)], stdout=subprocess.PIPE, text=True)
        procs.append(waiter)
        assert waiter.stdout.readline().strip() == 'ready'
        time.sleep(3)
        sink('W (mount A) is blocked in F_SETLKW, parked at the server (3 s given to park)')
        a.closing = True  # the harness watchdog takes this death as the test's own
        a.p.send_signal(signal.SIGKILL)
        a.p.wait()
        sink(f'A efs-fuse SIGKILLed (pid {a.p.pid})')
        waiter.wait()
        sink(f'W process exited with code {waiter.returncode} (its mount was gone)')
        t0 = time.time()
        holder.stdin.write('go\n')
        holder.stdin.flush()
        assert holder.stdout.readline().strip() == 'unlocked'
        sink('H unlocked at t=0')

        fd_b = os.open(path_b, os.O_RDWR)
        try:
            while time.time() - t0 < PRE_FENCE_SECONDS:
                time.sleep(1.0)
            sink(f't={time.time() - t0:6.1f}s F_GETLK from B (before fence): {getlk(fd_b)}')
            fenced_at = None
            for sec in range(PRE_FENCE_SECONDS + POST_FENCE_SECONDS):
                if fenced_at is None and time.time() - t0 >= PRE_FENCE_SECONDS:
                    fence = subprocess.run([str(k.MGMT), 'raft-session', c.ep(1), 'fence', uuid_a],
                                           capture_output=True, text=True)
                    fenced_at = time.time() - t0
                    sink(f't={fenced_at:6.1f}s operator fence of {uuid_a}: rc={fence.returncode} '
                         + ' '.join((fence.stdout + fence.stderr).split())[:300])
                    sink(f't={fenced_at:6.1f}s F_GETLK from B (after fence): {getlk(fd_b)}')
                try:
                    fcntl.lockf(fd_b, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    rc = 0
                    fcntl.lockf(fd_b, fcntl.LOCK_UN)
                except OSError as x:
                    rc = x.errno
                sink(f't={time.time() - t0:7.1f}s probe LOCK_EX|LOCK_NB from B: {name(rc)}')
                if rc == 0:
                    sink(f'B probe first succeeded at t={time.time() - t0:.1f}s '
                         f'({time.time() - t0 - fenced_at:.1f}s after the fence)' if fenced_at is not None
                         else f'B probe first succeeded at t={time.time() - t0:.1f}s (before any fence)')
                    break
                time.sleep(1.0)
            else:
                sink(f'B probe never succeeded (fence at t={fenced_at})')
        finally:
            os.close(fd_b)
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
    main(sys.argv[1] if len(sys.argv) > 1 else 'lock-fence')
