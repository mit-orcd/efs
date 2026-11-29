#!/usr/bin/env python3
"""K200 beside advisory locks: A writes under a lock and unlocks without fsync; B then locks, writes, fsyncs, unlocks;
A fsyncs. Whose bytes are read, and what B reads under its lock before writing. cwd = built tree."""
import fcntl, os, shutil, struct, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
from k33_daemons import Cluster, Mount
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}; env['EFS_TRANSPORT'] = 'tcp'
work = Path(tempfile.mkdtemp(prefix='efs-lk-', dir=os.environ.get('TMPDIR')))
c = Cluster(work, 'lk', [1, 2, 3], env)
def lock(fd, kind, on):
    if kind == 'flock': fcntl.flock(fd, fcntl.LOCK_EX if on else fcntl.LOCK_UN)
    else: fcntl.lockf(fd, fcntl.LOCK_EX if on else fcntl.LOCK_UN, 4096, 0)
def who(b): return {b'A' * 4096: 'A', b'B' * 4096: 'B', b'0' * 4096: 'old'}.get(b, 'other(%d)' % len(b))
try:
    c.start(1)
    for i in (2, 3): c.start(i, join=1)
    for i in (1, 2, 3): c.wait_log(i, r'raft-host: formed: 3 members')
    A = Mount(c, 1, 'a'); B = Mount(c, 2, 'b'); C = Mount(c, 3, 'c')
    for kind in ('flock', 'fcntl'):
        with open(A.path / kind, 'wb') as f: f.write(b'0' * 4096)
        a = os.open(A.path / kind, os.O_RDWR); b = os.open(B.path / kind, os.O_RDWR)
        lock(a, kind, True); assert os.pwrite(a, b'A' * 4096, 0) == 4096; lock(a, kind, False)
        lock(b, kind, True); seen = who(os.pread(b, 4096, 0))
        assert os.pwrite(b, b'B' * 4096, 0) == 4096; os.fsync(b); lock(b, kind, False)
        os.fsync(a)
        print(f'{kind}: B under its lock first read {seen}; after B fsync then A fsync a third mount reads '
              f'{who((C.path / kind).read_bytes())}', flush=True)
        os.close(a); os.close(b)
    A.close(); B.close(); C.close()
finally:
    c.stop_all(); shutil.rmtree(work, ignore_errors=True)
