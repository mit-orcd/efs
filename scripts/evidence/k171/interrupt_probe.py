#!/usr/bin/env python3
"""K171 step 2: signals sent to a process blocked in write() on a FUSE file.

Linux, fuse3 >= 3.12, an unprivileged mount (fusermount3). Builds interrupt_probe.c
into the work directory, mounts it there, prints one block of event times per
case and unmounts. Times are seconds after the first signal. About 60 s.
    python3 interrupt_probe.py <empty work directory>
"""
import ctypes, os, re, signal, subprocess, sys, tempfile, time
from pathlib import Path

work = Path(sys.argv[1]).resolve()
here = Path(__file__).resolve().parent
binary = work / 'interrupt_probe'
flags = subprocess.check_output(['pkg-config', '--cflags', '--libs', 'fuse3'], text=True).split()
subprocess.run(['cc', '-O1', '-Wall', '-pthread', str(here / 'interrupt_probe.c'), '-o', str(binary)] + flags,
               check=True)
libc = ctypes.CDLL(None, use_errno=True)
TGKILL = {'x86_64': 234, 'aarch64': 131}[os.uname().machine]


def now():
    return int(time.clock_gettime(time.CLOCK_MONOTONIC) * 1000)


def case(name, signals, threads=8, hold_ms=6000, flush_ms=0, writers=1, victim=0):
    """signals: (seconds after the first, 'tgkill' (the writing thread) or 'kill', signal)."""
    mnt = Path(tempfile.mkdtemp(prefix='mnt-', dir=work))
    log = work / (mnt.name + '.log')
    with open(log, 'w') as out:
        fs = subprocess.Popen([str(binary), 'fs', str(mnt), str(threads)], stderr=out,
                              env={**os.environ, 'HOLD_MS': str(hold_ms), 'FLUSH_MS': str(flush_ms)})
    procs, tids = [], []
    try:
        for _ in range(100):
            if os.path.ismount(mnt):
                break
            time.sleep(0.05)
        for _ in range(writers):
            p = subprocess.Popen([str(binary), 'write', str(mnt / 'f')], stdout=subprocess.PIPE, text=True)
            procs.append(p)
            tids.append(int(p.stdout.readline().split()[-1]))
            time.sleep(0.5)  # its request is with the server, or queued behind busy threads
        p, tid = procs[victim], tids[victim]
        print(f'== {name}: writer pid {p.pid} writing tid {tid} (all pids {[q.pid for q in procs]})')
        start = now()
        for at, how, sig in signals:
            time.sleep(max(0, (start + at * 1000 - now()) / 1000))
            if how == 'tgkill':
                assert libc.syscall(TGKILL, p.pid, tid, int(sig)) == 0
            else:
                os.kill(p.pid, sig)
            print(f'  {(now() - start) / 1000:7.3f} sent {signal.Signals(sig).name} by {how}')
        rc = p.wait(timeout=60)
        reaped = now()
        for q in procs:
            q.wait(timeout=60)
        events = []
        for line in log.read_text().splitlines() + p.stdout.read().splitlines():
            m = re.match(r't=(\d+) (.*)', line)
            if m:
                events.append((int(m[1]), m[2]))
        events.append((reaped, f'victim reaped, exit {rc}'))
        for t, text in sorted(events):
            print(f'  {(t - start) / 1000:7.3f} {text}')
    finally:
        for q in procs:
            if q.poll() is None:
                q.kill()
        subprocess.run(['fusermount3', '-u', '-z', str(mnt)])
        fs.wait(timeout=30)


print(os.uname().release, subprocess.check_output(['pkg-config', '--modversion', 'fuse3'], text=True).strip())
case('SIGKILL', [(0, 'kill', signal.SIGKILL)])
case('SIGTERM, default action', [(0, 'kill', signal.SIGTERM)])
case('handled SIGUSR1 to the writing thread, SIGKILL 2 s later',
     [(0, 'tgkill', signal.SIGUSR1), (2, 'kill', signal.SIGKILL)])
case('handled SIGUSR1 to the process, SIGKILL 2 s later',
     [(0, 'kill', signal.SIGUSR1), (2, 'kill', signal.SIGKILL)])
case('handled SIGUSR1 only', [(0, 'tgkill', signal.SIGUSR1)])
case('SIGKILL, the flush at exit held 3 s', [(0, 'kill', signal.SIGKILL)], flush_ms=3000)
case('SIGKILL, the only server thread held in that write', [(0, 'kill', signal.SIGKILL)], threads=1)
