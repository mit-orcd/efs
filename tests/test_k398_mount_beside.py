#!/usr/bin/env python3
"""K398 rebase red: a mount started beside one re-formed server and two old ones mounts the old cluster, or says why not.

Old cluster of three with a file. Member 1 stops; a new cluster is formed with its first member at that address.
A mount is then started through old member 2. It passes when the mount shows the old tree, or is refused with a
message that names the re-formed node 1 as another cluster. Today it is refused and blames the old member 3.

Needs FUSE and the built efsd, efs-fuse and efs-mgmt; EFS_STORE_ROOT and EFS_MOUNT_ROOT set.
"""
import os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k

OLD = b'old cluster\n'
env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
work = Path(tempfile.mkdtemp(prefix='efs-k398-beside-', dir=os.environ.get('TMPDIR')))
old = k.Cluster(work, 'old', [1, 2, 3], env)
new = k.Cluster(work, 'new', [1, 2, 3], env)
mounts = []


def form(c):
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1)
    c.wait_members([1, 2, 3], 3)


try:
    form(old)
    m = k.Mount(old, 2, 'w')
    mounts.append(m)
    with open(m.path / 'f', 'xb') as f:
        f.write(OLD)
        f.flush()
        os.fsync(f.fileno())
    m.close()
    mounts.remove(m)
    old.stop(1)
    new.ports[1] = old.ports[1]
    form(new)
    m = k.Mount(new, 1, 'probe')  # the new first member answers a mount: without this it may still be unready
    m.close()
    try:
        mounts.append(k.Mount(old, 2, 'late'))
    except AssertionError as e:
        assert 'did not come up' in str(e), e
        log = (old.dir / 'late.log').read_text(errors='replace')
        assert 'another cluster' in log and 'node 1' in log, f'refused, but the reason is wrong: {log[-1500:]}'
    else:
        got = sorted(os.listdir(mounts[-1].path))
        assert got == ['f'] and (mounts[-1].path / 'f').read_bytes() == OLD, f'the mount sees {got}'
    print('K398: a mount beside one re-formed server mounts the old cluster or says why not PASS')
finally:
    for m in mounts:
        m.close()
    new.stop_all()
    old.stop_all()
