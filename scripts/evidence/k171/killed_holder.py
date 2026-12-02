#!/usr/bin/env python3
"""K171/K226: a record-lock holder with unflushed bytes is SIGKILLed while every member is SIGSTOPped.

    python3 killed_holder.py <built tree> <members resume after s> [<s> ...]

Printed per delay: when the holder could be waited for, when a process on a second mount got the lock, and how many
bytes that process then read. Three loopback daemons and two mounts (the tree's tests/k33_daemons.py; TCP).
"""
import fcntl, os, select, signal, subprocess, sys, tempfile, time, shutil
from pathlib import Path

HOLDER = '''
import fcntl, os, sys, time
fd = os.open(sys.argv[1], os.O_WRONLY | os.O_CREAT, 0o644)
fcntl.lockf(fd, fcntl.LOCK_EX)
print('open', flush=True); sys.stdin.readline()
os.write(fd, b'x' * 98304); print('written', flush=True); time.sleep(300)
'''
tree, delays = Path(sys.argv[1]).resolve(), [float(x) for x in sys.argv[2:]]
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k
work = Path(tempfile.mkdtemp(prefix='efs-k171-holder-', dir=os.environ.get('TMPDIR')))
env = {**os.environ, 'EFS_TRANSPORT': 'tcp'}
c = k.Cluster(work, 'c', (1, 2, 3), env)
p = None
try:
    c.start(1); c.start(2, join=1); c.start(3, join=1)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    m = k.Mount(c, 1, 'mnt', env=c.env); other = k.Mount(c, 2, 'other', env=c.env)
    for n, delay in enumerate(delays):
        p = subprocess.Popen([sys.executable, '-c', HOLDER, str(m.path / f'f{n}')], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, text=True)
        assert p.stdout.readline().strip() == 'open'
        b = os.open(other.path / f'f{n}', os.O_RDWR)
        for i in (1, 2, 3): c.procs[i].send_signal(signal.SIGSTOP)
        p.stdin.write('go\n'); p.stdin.flush(); assert p.stdout.readline().strip() == 'written'
        t = time.monotonic(); p.kill(); gone = None; resumed = False
        while gone is None or not resumed:
            now = time.monotonic() - t
            if gone is None and p.poll() is not None: gone = now
            if not resumed and now >= delay:
                for i in (1, 2, 3): c.procs[i].send_signal(signal.SIGCONT)
                resumed = True
            assert now < 150
            time.sleep(0.01)
        got = None
        while got is None and time.monotonic() - t < delay + 40:
            try:
                fcntl.lockf(b, fcntl.LOCK_EX | fcntl.LOCK_NB); got = time.monotonic() - t
            except OSError:
                time.sleep(0.05)
        print(f'silent {delay:g} s: holder gone after {gone:.2f} s; second mount got the lock '
              f'{"after %.2f s" % got if got else "never within %g s" % (delay + 40)}; its read then: '
              f'{len(os.pread(b, 98304, 0))} bytes', flush=True)
        os.close(b)
    lines = [x for x in m.text().splitlines() if 'flush-lock' in x or 'stage=behind' in x]
    for x in lines[:6]: print('   ', x[:180])
    m.close(); other.close()
finally:
    if p and p.poll() is None: p.kill()
    for q in c.procs.values(): q.send_signal(signal.SIGCONT)
    c.stop_all(); shutil.rmtree(work, ignore_errors=True)
