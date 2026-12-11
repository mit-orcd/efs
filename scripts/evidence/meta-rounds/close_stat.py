#!/usr/bin/env python3
"""K301: 512 MiB written without fsync(), close(), then stat() and chmod() at once on the same mount, 10 files.
Every call must succeed and stat() must give the full size. usage: close_stat.py TREE OUT"""
import os, sys, time
from pathlib import Path
tree, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons
from k33_daemons import Cluster, Mount
k33_daemons.EFSD, k33_daemons.FUSE, k33_daemons.MGMT = tree / 'efsd', tree / 'efs-fuse', tree / 'efs-mgmt'
out.mkdir()
env = dict(os.environ, EFS_TRANSPORT='tcp')
c = Cluster(out, 'c', [1, 2, 3, 4], env)
bad = 0
try:
    c.start(1, quota='16G')
    for i in (2, 3, 4):
        c.start(i, join=1, quota='16G')
    for i in (1, 2, 3, 4):
        c.wait_log(i, r'raft-host: formed: 4 members', timeout=180)
    time.sleep(5)
    m = Mount(c, 1, 'm', env=env)
    block = os.urandom(1 << 20)
    for n in range(10):
        p = m.path / f'f{n}'
        fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        for _ in range(512):
            assert os.write(fd, block) == len(block)
        os.close(fd)
        t = time.monotonic()
        try:
            size = os.stat(p).st_size
            a = time.monotonic() - t
            os.chmod(p, 0o600)
            ok = size == 512 << 20
            print(f'file {n}: stat size={size} in {a:.3f} s, chmod done at {time.monotonic() - t:.3f} s', flush=True)
        except OSError as e:
            ok = False
            print(f'file {n}: {e} after {time.monotonic() - t:.3f} s', flush=True)
        bad += not ok
        os.unlink(p)
    m.close()
finally:
    c.stop_all()
print('close_stat FAIL' if bad else 'close_stat PASS')
sys.exit(bool(bad))
