#!/usr/bin/env python3
"""K538 arm: does an attribute read of a healthy file on mount B stand behind a parked read of a dead holder's file?

Three mounts. C is alive and writes G every 0.2 s, so it holds G's cache rights. A writes F, keeps it open, and its
efs-fuse is SIGKILLed while it holds F's rights (a dead holder, never fenced). From B:
  control: stat of G once a second for 20 s, nothing parked on B (expect milliseconds);
  arm 1:   one stat of F (a LOOKUP that parks, 30 s to EIO), then stat of G once a second for 60 s;
  arm 3:   three stats of F started together, then stat of G once a second for 60 s.
Bounded driver: one outstanding call per kind (one G call at a time, in the main process; each F stat is its own
short-lived process that runs one os.stat and exits). Prints every call: issued second, seconds taken, errno.

  EFS_STORE_ROOT=/data1/09/<run>/store TMPDIR=/tmp/efs/mounts/<run> EFS_EVIDENCE_PORTS=21000-21999 \
      python3 scripts/evidence/setattr-stale/stat_behind_parked.py <run>
"""
import errno
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tests'))
import k33_daemons as k  # noqa: E402

CONTROL_SECONDS = 20
ARM_SECONDS = 60

WRITER_G = r'''
import os, sys, time
fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT, 0o644)
print("writing", flush=True)
i = 0
while True:
    os.pwrite(fd, b"%04d" % (i % 10000), 0)
    i += 1
    time.sleep(0.2)
'''

HOLDER_F = r'''
import os, sys, time
fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT, 0o644)
os.write(fd, b"x" * 65536)
print("written", flush=True)
time.sleep(100000)
'''

STAT_ONCE = r'''
import errno, os, sys, time
t = time.monotonic()
try:
    os.stat(sys.argv[1]); rc = 0
except OSError as x:
    rc = x.errno
print(f"{time.monotonic() - t:.3f} {rc}", flush=True)
'''


def name(e):
    return errno.errorcode.get(e, str(e)) if e else 'OK'


def sink(line):
    print(line, flush=True)


def g_stats(g_path, t0, seconds, tag):
    """One G stat per second in this process; each line: issued second, seconds taken, errno."""
    for sec in range(seconds):
        due = t0 + sec
        while time.monotonic() < due:
            time.sleep(0.01)
        issued = time.monotonic() - t0
        s = time.monotonic()
        try:
            os.stat(g_path)
            rc = 0
        except OSError as x:
            rc = x.errno
        sink(f'{tag} G stat issued t={issued:6.2f}s took {time.monotonic() - s:8.3f}s {name(rc)}')


def main(run):
    store = Path(os.environ['EFS_STORE_ROOT'])
    mounts_root = Path(os.environ['TMPDIR'])
    if not os.access(store.parent, os.W_OK):
        sys.exit(f'{store.parent} is not writable: stop and report the path')
    store.mkdir(parents=True, exist_ok=True)
    mounts_root.mkdir(parents=True, exist_ok=True)
    work = Path('/tmp/efs/runs') / run
    work.mkdir(parents=True, exist_ok=True)

    c = None
    procs = []
    a = b = cm = None
    try:
        env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
        env['EFS_TRANSPORT'] = 'tcp'
        c = k.Cluster(work, 'c', (1, 2, 3), env)
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        a = k.Mount(c, 1, 'a')
        b = k.Mount(c, 2, 'b')
        cm = k.Mount(c, 3, 'c')
        g_w = cm.path / 'g'
        f_a = a.path / 'f'
        f_b = b.path / 'f'
        g_b = b.path / 'g'

        writer = subprocess.Popen([sys.executable, '-c', WRITER_G, str(g_w)], stdout=subprocess.PIPE, text=True)
        procs.append(writer)
        assert writer.stdout.readline().strip() == 'writing'
        time.sleep(1.0)
        sink('C (mount 3) writes G every 0.2 s: it holds G\'s rights')

        t0 = time.monotonic()
        g_stats(g_b, t0, CONTROL_SECONDS, 'control')

        holder = subprocess.Popen([sys.executable, '-c', HOLDER_F, str(f_a)], stdout=subprocess.PIPE, text=True)
        procs.append(holder)
        assert holder.stdout.readline().strip() == 'written'
        sink('A (mount 1) wrote F (64 KiB) and keeps it open: it holds F\'s rights')
        a.closing = True
        a.p.send_signal(signal.SIGKILL)
        a.p.wait()
        sink(f'A efs-fuse SIGKILLed (pid {a.p.pid}): F\'s holder is dead, never fenced')
        time.sleep(1.0)

        for arm, ahead in (('arm1', 1), ('arm3', 3)):
            t0 = time.monotonic()
            stats = []
            for n in range(ahead):
                p = subprocess.Popen([sys.executable, '-c', STAT_ONCE, str(f_b)], stdout=subprocess.PIPE, text=True)
                stats.append((n + 1, p, t0))
                sink(f'{arm} F stat #{n + 1} from B issued at t=0.00s (parks on the dead holder)')
            # the G stats run here, one at a time, while the F stats are ahead
            g_stats(g_b, time.monotonic(), ARM_SECONDS, arm)
            for n, p, started in stats:
                out, _ = p.communicate(timeout=120)
                dur, rc = out.split()
                sink(f'{arm} F stat #{n} finished: took {float(dur):.3f}s {name(int(rc))} '
                     f'(issued at t=0.00s; the arm\'s G stats began together)')
        sink('arms done')
    finally:
        for p in procs:
            try:
                p.kill()
                p.wait()
            except Exception:
                pass
        for m in (cm, b, a):
            if m is not None:
                try:
                    m.close()
                except Exception as x:
                    sink(f'close of {m.path} raised {x!r}')
        if c is not None:
            c.stop_all()
    sink('done')


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'stat-behind')
