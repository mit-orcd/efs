#!/usr/bin/env python3
"""K498/1.0.1: a cluster formed and filled by the 1.0 release starts with the tree's binaries, without --init-cluster.

EFS_OLD_DIR names a built checkout of v1.0.0-alpha. Three members: the old daemons form and fill, stop, the tree's
daemons start on the same stores with the plain start the old launchers use. Run from the repository root:
EFS_OLD_DIR=... python3 scripts/evidence/k498/open_10_store.py
"""
import hashlib, os, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k

old = Path(os.environ['EFS_OLD_DIR']).resolve()
new = k.EFSD, k.FUSE, k.MGMT
env = {key: val for key, val in os.environ.items() if not key.startswith(('EFS_FAULT_', 'EFS_OLD_'))}
work = Path(tempfile.mkdtemp(prefix='efs-k498-10-', dir=os.environ.get('TMPDIR'))).resolve()
c = k.Cluster(work, 'ten', [1, 2, 3], env)
sums = {}


def files(mnt, names):
    for n in names:
        data = os.urandom(3 * 1024 * 1024 if len(n) % 2 else 4096)
        with open(mnt / n, 'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        sums[n] = hashlib.sha256(data).hexdigest()


def exact(mnt):
    bad = [n for n, want in sums.items() if hashlib.sha256((mnt / n).read_bytes()).hexdigest() != want]
    assert not bad, bad
    return f'{len(sums)} files exact'


def identities():
    return {i: (c.dir / f'n{i}' / 'mdraft' / 'identity.bin').read_bytes() for i in (1, 2, 3)}


try:
    k.EFSD, k.FUSE, k.MGMT = old / 'efsd', old / 'efs-fuse', old / 'efs-mgmt'
    c.start(1, init=False)
    c.start(2, join=1)
    c.start(3, join=1)
    c.wait_members([1, 2, 3], 3)
    due = time.monotonic() + 60
    while (got := k.mgmt(env, 'raft-mkfs', c.ep(1)))[0] != 0:
        assert time.monotonic() < due, got[1]
        time.sleep(0.5)
    m = k.Mount(c, 1, 'old')
    files(m.path, ['a', 'bb', 'ccc', 'dddd'])
    print('1.0 formed, filled:', exact(m.path), flush=True)
    m.close()
    for i in (3, 2, 1):
        c.stop(i)
    before = identities()

    k.EFSD, k.FUSE, k.MGMT = new
    c.start(1, init=False)             # the plain start: no --init-cluster, as an upgraded seed
    c.start(2, join=1)
    c.start(3, join=1)
    c.wait_members([1, 2, 3], 3)
    m = k.Mount(c, 1, 'new')
    print('the tree on the 1.0 stores:', exact(m.path), flush=True)
    files(m.path, ['after', 'after2'])
    print('and writes:', exact(m.path), flush=True)
    m.close()
    for i in (1, 2, 3):
        assert 'founded cluster' not in c.log(i) and 'has no member identity' not in c.log(i)
    print('identity bytes unchanged:', {i: before[i] == v for i, v in identities().items()})
    print('PASS: a formed 1.0 cluster starts without --init-cluster')
finally:
    c.stop_all()
