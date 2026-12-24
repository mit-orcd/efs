#!/usr/bin/env python3
"""Two mounts, three members: what chmod, utimensat and chown return for a file another mount holds, and the cost
of a parked fcntl(F_SETLKW) waiter on the leader.

Mount A writes a file and keeps it open in its own process (its delegation stays with A). Mount B then calls chmod(),
utimensat() and chown() on the same file, ten rounds: per call the errno, the seconds, and whether the change
showed on B. Then CPU: the three members' utime+stime over 10 s with no waiter, with one process parked in
fcntl(F_SETLKW) on a range A holds, and with ten parked waiters.

Run on a mount host from a built tree (the tree's tests/k33_daemons.py drives the members and mounts):
  EFS_STORE_ROOT=/data1/NN/<run>/store TMPDIR=/tmp/efs/mounts/<run> EFS_EVIDENCE_PORTS=21000-21999 \
      python3 scripts/evidence/setattr-stale/cell.py <run>
Exit 0 when every arm ran; the readings are printed for the report (the verdict is the report's, not the exit code)."""
import errno
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tests'))
import k33_daemons as k  # noqa: E402

ROUNDS = 10
CPU_SECONDS = 10
TICKS = os.sysconf('SC_CLK_TCK')

WRITER = r'''
import os, sys, time
fd = os.open(sys.argv[1], os.O_RDWR)
for n in range(3):  # several writes and reads: a mount asks for its cache rights (the delegation) at the third use
    os.pwrite(fd, b"x" * 4096, n * 4096)
    os.pread(fd, 4096, n * 4096)
os.fsync(fd)
time.sleep(1.0)
print("ready", flush=True)
time.sleep(float(sys.argv[2]))
'''

LOCKER = r'''
import fcntl, os, sys, time
fd = os.open(sys.argv[1], os.O_RDWR)
fcntl.lockf(fd, fcntl.LOCK_EX)
print("ready", flush=True)
time.sleep(float(sys.argv[2]))
'''

WAITER = r'''
import fcntl, os, sys
fd = os.open(sys.argv[1], os.O_RDWR)
print("ready", flush=True)
fcntl.lockf(fd, fcntl.LOCK_EX)
print("granted", flush=True)
'''


def start_members(work):
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    return c


def call(fn):
    t0 = time.time()
    try:
        fn()
        e = 0
    except OSError as x:
        e = x.errno
    return e, time.time() - t0


def rights(c, ino):
    out = []
    for i in (1, 2, 3):
        r = subprocess.run([str(k.MGMT), 'raft-rights-holder', c.ep(i), str(ino)], capture_output=True, text=True)
        out.append(' '.join((r.stdout + r.stderr).split())[:160])
    return out


def rounds(c, path_a, path_b):
    print('-- arm 1: chmod, utimensat, chown from mount B on a file mount A holds open (A writes, keeps the file open)', flush=True)
    ino = os.stat(path_a).st_ino
    for r in range(ROUNDS):
        mode = 0o600 if r % 2 else 0o640
        before = os.stat(path_b)
        for i, text in enumerate(rights(c, ino), 1):
            print(f'  rights holder via member {i} (ino {ino}): {text}', flush=True)
        e1, t1 = call(lambda: os.chmod(path_b, mode))
        mode_now = os.stat(path_b).st_mode & 0o7777
        e2, t2 = call(lambda: os.utime(path_b, (1600000000 + r, 1600000000 + r)))
        mtime_now = os.stat(path_b).st_mtime
        e3, t3 = call(lambda: os.chown(path_b, -1, os.getgid()))
        print(f'round {r:2d}  chmod {errno.errorcode.get(e1, e1)} {t1:.2f}s mode_changed={int(mode_now != (before.st_mode & 0o7777))}'
              f'  utimensat {errno.errorcode.get(e2, e2)} {t2:.2f}s mtime_changed={int(mtime_now != before.st_mtime)}'
              f'  chown {errno.errorcode.get(e3, e3)} {t3:.2f}s', flush=True)


def cpu_ticks(c):
    total = 0
    for i in (1, 2, 3):
        pid = c.procs[i].pid
        f = open(f'/proc/{pid}/stat').read().rsplit(')', 1)[1].split()
        total += int(f[11]) + int(f[12])
    return total


def cpu_arm(c, label, procs_fn, path_a, path_b):
    procs = procs_fn()
    time.sleep(1.0)
    t0 = cpu_ticks(c)
    time.sleep(CPU_SECONDS)
    t1 = cpu_ticks(c)
    print(f'CPU {label}: members used {(t1 - t0) / TICKS:.2f} s CPU in {CPU_SECONDS} s (utime+stime, three members)', flush=True)
    for p in procs:
        p.kill()
        p.wait()


def main(run):
    store = Path(os.environ['EFS_STORE_ROOT'])
    mounts_root = Path(os.environ['TMPDIR'])
    if not os.access(store.parent, os.W_OK):
        sys.exit(f'{store.parent} is not writable: stop and report the path')
    store.mkdir(parents=True, exist_ok=True)
    mounts_root.mkdir(parents=True, exist_ok=True)
    work = Path('/tmp/efs/runs') / run
    work.mkdir(parents=True, exist_ok=True)
    c = start_members(work)
    a = b = None
    holders = []
    try:
        a = k.Mount(c, 1, 'a')
        b = k.Mount(c, 2, 'b')
        path_a, path_b = a.path / 'f', b.path / 'f'
        path_a.write_bytes(b'x' * 4096)
        writer = subprocess.Popen([sys.executable, '-c', WRITER, str(path_a), '600'], stdout=subprocess.PIPE, text=True)
        holders.append(writer)
        assert writer.stdout.readline().strip() == 'ready'
        rounds(c, path_a, path_b)
        writer.kill()
        writer.wait()
        holders.remove(writer)

        locker = subprocess.Popen([sys.executable, '-c', LOCKER, str(path_a), '600'], stdout=subprocess.PIPE, text=True)
        holders.append(locker)
        assert locker.stdout.readline().strip() == 'ready'
        cpu_arm(c, 'no waiter', lambda: [], path_a, path_b)

        def one():
            p = subprocess.Popen([sys.executable, '-c', WAITER, str(path_b)], stdout=subprocess.PIPE, text=True)
            p.stdout.readline()
            return [p]
        cpu_arm(c, '1 parked waiter', one, path_a, path_b)

        def ten():
            ps = []
            for _ in range(10):
                p = subprocess.Popen([sys.executable, '-c', WAITER, str(path_b)], stdout=subprocess.PIPE, text=True)
                p.stdout.readline()
                ps.append(p)
            return ps
        cpu_arm(c, '10 parked waiters', ten, path_a, path_b)
        locker.kill()
        locker.wait()
        holders.remove(locker)
    finally:
        for p in holders:
            p.kill()
            p.wait()
        for m in (b, a):
            if m is not None:
                m.close()
        c.stop_all()


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'setattr-cell')
