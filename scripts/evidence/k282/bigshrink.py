#!/usr/bin/env python3
"""K282: sweep round time of a large file, where a lane needs several sweep entries. usage: bigshrink.py TREE MIB
TREE is built, with instr.py applied. Needs EFS_STORE_ROOT; mounts go under TMPDIR. Two 4 KiB shrinks, then one to 0."""
import os, re, sys, tempfile, time
from pathlib import Path
tree = Path(sys.argv[1]); mib = int(sys.argv[2]); sys.path.insert(0, str(tree / 'tests'))
import k33_daemons
from k33_daemons import Cluster, Mount
k33_daemons.EFSD, k33_daemons.FUSE = tree / 'efsd', tree / 'efs-fuse'
work = Path(tempfile.mkdtemp(prefix='efs-big-', dir=os.environ.get('TMPDIR')))
c = Cluster(work, 'c', [1, 2, 3], dict(os.environ, EFS_TRANSPORT='tcp'))
rounds = lambda: [m for i in (1, 2, 3) for m in re.findall(r'k282-round (.*)', c.log(i))]
try:
    c.start(1, quota='8G'); c.start(2, join=1, quota='8G'); c.start(3, join=1, quota='8G')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members', timeout=120)
    a = Mount(c, 1, 'a')
    fd = os.open(a.path / 'f', os.O_RDWR | os.O_CREAT, 0o644)
    blk = os.urandom(1 << 20)
    for n in range(mib):
        os.pwrite(fd, blk, n << 20)
    os.fsync(fd)
    size = mib << 20
    for what, new in (('shrink by 4 KiB', size - 4096), ('shrink by 4 KiB', size - 8192), ('shrink to 0', 0)):
        have = len(rounds()); t = time.time()
        os.ftruncate(fd, new); took = time.time() - t
        while time.time() - t < 200 and len(rounds()) == have:
            time.sleep(0.2)
        print('%d MiB, %s: ftruncate 0 after %.3fs; %s; load %.0f' % (mib, what, took, rounds()[have:], os.getloadavg()[0]), flush=True)
    os.close(fd)
finally:
    c.stop_all()
    import shutil; shutil.rmtree(work, ignore_errors=True)
