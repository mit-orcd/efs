#!/usr/bin/env python3
"""K171: chmod() and utimens() from an application on a silent cluster: what they return and after how long.

    python3 setattr_silent.py <built tree>

Three loopback daemons and one efs-fuse mount (the tree's tests/k33_daemons.py; TCP). Two files are made and looked
at, every member is SIGSTOPped, and one process calls chmod() on the first, another utimens() (os.utime) on the
second. A call still running after 220 s is reported so; the members are resumed and its result is printed then.
Asserts nothing. Works under $TMPDIR (deleted at the end).
"""
import errno
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

LIMIT_S = 220
CALL = '''
import errno, os, sys, time
path, op = sys.argv[1:]
sys.stdin.readline()
began = time.monotonic()
try:
    os.chmod(path, 0o600) if op == 'chmod' else os.utime(path, (1, 1))
    got = '0'
except OSError as e:
    got = errno.errorcode.get(e.errno, str(e.errno))
print(f'{got} {time.monotonic() - began:.2f}', flush=True)
'''


def main():
    tree = Path(sys.argv[1]).resolve()
    sys.path.insert(0, str(tree / 'tests'))
    import k33_daemons as k
    assert k.fuse_ok(), 'no /dev/fuse, fusermount3 or efs-fuse'
    work = Path(tempfile.mkdtemp(prefix='efs-k171-setattr-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        m = k.Mount(c, 1, 'mnt', env=c.env)
        calls = {}
        for op in ('chmod', 'utimens'):
            path = m.path / op
            path.write_bytes(b'x')
            calls[op] = subprocess.Popen([sys.executable, '-c', CALL, str(path), op],
                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        for i in (1, 2, 3):
            c.procs[i].send_signal(signal.SIGSTOP)
        for op, p in calls.items():
            p.stdin.write('go\n')
            p.stdin.flush()
        began = time.monotonic()
        while any(p.poll() is None for p in calls.values()) and time.monotonic() - began < LIMIT_S:
            time.sleep(0.1)
        late = [op for op, p in calls.items() if p.poll() is None]
        for op in late:
            print(f'{op}: still running {LIMIT_S} s after the call', flush=True)
        for i in (1, 2, 3):
            c.procs[i].send_signal(signal.SIGCONT)
        for op, p in calls.items():
            got = p.communicate(timeout=60)[0].split()
            print(f'{op}: returned {got[0]} after {got[1]} s{" (members resumed first)" if op in late else ""}',
                  flush=True)
    finally:
        for p in c.procs.values():
            p.send_signal(signal.SIGCONT)
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)


main()
