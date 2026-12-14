#!/usr/bin/env python3
# K388 A1: what a mode-000 file does on this mount for its owner (no probe involved). Run from the tree root.
import os, sys, shutil
from pathlib import Path
src = Path(__file__).with_name('anchor.py').read_text()
ns = {'__file__': str(Path(__file__).with_name('anchor.py'))}
exec(src[:src.index('try:\n    for i in (1, 2, 3):')], ns)
c, work, env, Mount = (ns[k] for k in ('c', 'work', 'env', 'Mount'))
m = None
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='8G')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    m = Mount(c, 1, 'a-1', env=env)
    p = m.path / 'f'
    p.write_bytes(b'x')
    os.chmod(p, 0)
    for how, fl in (('read', os.O_RDONLY), ('write', os.O_WRONLY)):
        try:
            os.close(os.open(p, fl))
            print('PERM open', how, 'allowed')
        except OSError as e:
            print('PERM open', how, 'errno', e.errno)
    print('PERM mount', [ln.split()[2:4] for ln in open('/proc/mounts') if ln.split()[1] == str(m.path)])
finally:
    if m:
        m.closing = True
        m.close()
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
