#!/usr/bin/env python3
"""Repeated shrinking ftruncate() of one file never returns EBUSY on a healthy cluster (found by K269, base too).

Three private loopback members, one mount. An 8 MiB file (64 write lanes): each round appends nine blocks (fsync() after each),
then shrinks by one block, so every new length is larger than the one before (a shrink to a smaller length would
prune the fence history and hide the defect). 40 rounds (the history holds 32), no pause. Every ftruncate() must return 0 and st_size
must be the new size.
EFS_STORE_ROOT puts the stores somewhere else than TMPDIR."""
import os, shutil, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, Mount, fuse_ok

SHRINKS, BLOCK, BASE = int(os.environ.get('SHRINKS', 40)), 4096, 8 << 20

if not fuse_ok():
    print('SKIP: no FUSE')
    sys.exit(0)
work = Path(tempfile.mkdtemp(prefix='efs-krs-', dir=os.environ.get('TMPDIR')))
stores = Path(tempfile.mkdtemp(prefix='efs-krs-n-', dir=os.environ.get('EFS_STORE_ROOT') or work))
env = dict(os.environ, EFS_TRANSPORT=os.environ.get('EFS_TRANSPORT') or 'tcp')
c = Cluster(work, 'c', [1, 2, 3], env)
passed = False
try:
    for i in (1, 2, 3):
        c.start(i, join=1 if i > 1 else None, store=str(stores / f'n{i}'))
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    a = Mount(c, 1, 'a')
    fa = os.open(a.path / 'f', os.O_RDWR | os.O_CREAT, 0o644)
    os.pwrite(fa, os.urandom(BASE), 0)
    os.fsync(fa)
    size, slowest = BASE, 0.0
    for n in range(SHRINKS):
        for _ in range(9):  # as scripts/evidence/k280/shrink.py ONLY=2: nine appends, each fsync()ed
            os.pwrite(fa, b'x' * BLOCK, size)
            os.fsync(fa)
            size += BLOCK
        size -= BLOCK
        t = time.time()
        try:
            os.ftruncate(fa, size)
            slowest = max(slowest, time.time() - t)
        except OSError as e:
            raise AssertionError(f'shrink {n + 1}: ftruncate({size}) -> {e.strerror} after {time.time() - t:.1f} s; st_size {os.fstat(fa).st_size}')
        os.fsync(fa)
        assert os.fstat(fa).st_size == size, (n, 'st_size', os.fstat(fa).st_size, size)
    os.close(fa)
    passed = True
    print(f'PASS: {SHRINKS} shrinks of one file, every ftruncate() returned 0, the slowest took {slowest:.2f} s')
finally:
    c.stop_all()
    if passed:
        shutil.rmtree(stores)
        shutil.rmtree(work)
    else:
        print(f'kept {work} {stores}', file=sys.stderr)
