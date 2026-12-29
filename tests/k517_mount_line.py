#!/usr/bin/env python3
"""K517 on a real mount: with two of three members stopped, what each call returns and the reply-eio ... was=EBUSY line.

Three loopback members and one mount (tests/k33_daemons.py). Run from a built tree on a mount host:
  EFS_STORE_ROOT=<run>/store TMPDIR=/tmp/efs/mounts/<run> python3 tests/k517_mount_line.py
Require EIO and a converted reply. A successful call did not exercise the fault."""
import errno
import os
import signal
import sys
import tempfile
import time
from pathlib import Path

import k33_daemons as k  # noqa: E402

work = Path(tempfile.mkdtemp(prefix='astra107-k517-', dir=os.environ['TMPDIR']))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
c = k.Cluster(work, 'c', (1, 2, 3), env)
seen = {}
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    m = k.Mount(c, 1, 'mnt')
    d = m.path / 'd'
    d.mkdir()
    (d / 'f').write_bytes(b'x' * 100)
    os.setxattr(d / 'f', 'user.k517', b'v')
    os.symlink('f', d / 'l')
    # Opened while the members answer: without a quorum a path call ends in LOOKUP, which was EIO already.
    ffd, dfd, lfd = os.open(d / 'f', os.O_RDWR), os.open(d, os.O_RDONLY | os.O_DIRECTORY), os.open(d / 'l', os.O_PATH | os.O_NOFOLLOW)
    for i in (2, 3):
        c.procs[i].send_signal(signal.SIGSTOP)
    time.sleep(2)
    for name, call in (('fgetxattr', lambda: os.getxattr(ffd, 'user.k517')), ('flistxattr', lambda: os.listxattr(ffd)),
                       ('fsetxattr', lambda: os.setxattr(ffd, 'user.k517', b'w')), ('readdir', lambda: os.listdir(dfd)),
                       ('readlinkat', lambda: os.readlink('', dir_fd=lfd))):
        t0 = time.time()
        try:
            call()
            e = 0
        except OSError as x:
            e = x.errno
        seen[name] = e
        print(f'{name}: {errno.errorcode.get(e, e)} after {time.time() - t0:.1f} s', flush=True)
    for i in (2, 3):
        c.procs[i].send_signal(signal.SIGCONT)
    for fd in (ffd, dfd, lfd):
        os.close(fd)
    lines = [ln for ln in m.text().splitlines() if 'reply-eio' in ln]
    print('\n'.join(lines[:12]))
finally:
    for p in c.procs.values():
        if p.poll() is None:
            p.send_signal(signal.SIGCONT)
    c.stop_all()
    print(f'kept {work}')
converted = [ln for ln in lines if 'was=EBUSY' in ln]
ok = bool(converted) and all(e == errno.EIO for e in seen.values())
print(f'K517 mount: {len(converted)} converted lines, EBUSY calls {sum(e == errno.EBUSY for e in seen.values())}: {"PASS" if ok else "FAIL"}')
sys.exit(0 if ok else 1)
