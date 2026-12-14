#!/usr/bin/env python3
# K388 A1, negative cells: what a process that is not the mount's helper (same uid) gets. Needs proto.py and proto2.py.
import os, sys, shutil
from pathlib import Path
src = Path(__file__).with_name('anchor.py').read_text()
ns = {'__file__': str(Path(__file__).with_name('anchor.py'))}
exec(src[:src.index('try:\n    for i in (1, 2, 3):')], ns)
c, work, env, Mount = (ns[k] for k in ('c', 'work', 'env', 'Mount'))


def got(fn):
    try:
        fn()
        return 'ANSWERED'
    except OSError as e:
        return os.strerror(e.errno)


m = None
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='8G')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    m = Mount(c, 1, 'a-1', env=env)
    p = m.path / 'f'
    p.write_bytes(b'x')
    by = m.path / f'.k388.{os.stat(p).st_ino}'
    print('NEG stat of the by-inode name:', got(lambda: os.stat(by)))
    print('NEG open of the by-inode name:', got(lambda: os.close(os.open(by, os.O_RDONLY))))
    print('NEG setxattr on the by-inode name:', got(lambda: os.setxattr(by, 'system.efs.k388', b'')))
    print('NEG setxattr on the file:', got(lambda: os.setxattr(p, 'system.efs.k388', b'')))
    print('NEG getxattr on the file:', got(lambda: os.getxattr(p, 'system.efs.k388')))
    print('NEG names in the root:', sorted(os.listdir(m.path)), 'listxattr:', os.listxattr(p))
finally:
    if m:
        m.closing = True
        m.close()
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
