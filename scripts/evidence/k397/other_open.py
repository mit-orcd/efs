#!/usr/bin/env python3
"""K397 measurement: what another mount's open() of a just-created file returns, and after how long, on a healthy
cluster. Usage, from the tree's top with efsd and efs-fuse built and EFS_STORE_ROOT, EFS_MOUNT_ROOT set:
    python3 scripts/evidence/k397/other_open.py [FILES]
Three members, two mounts. Mount A creates a file and keeps it open; mount B opens it at once."""
import os, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path('tests').resolve()))
import k33_daemons as k

count = int(sys.argv[1]) if len(sys.argv) > 1 else 200
env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
cluster = k.Cluster(Path(tempfile.mkdtemp(prefix='efs-k397-open-')), 'cluster', [1, 2, 3], env)
took, failed, mounts = [], [], []
try:
    for node in (1, 2, 3):
        cluster.start(node, join=None if node == 1 else 1, quota='1G')
    cluster.wait_members([1, 2, 3], 3)
    for node, name in ((1, 'a'), (2, 'b')):
        mounts.append(k.Mount(cluster, node, name))
    a, b = mounts
    for i in range(count):
        own = os.open(a.path / f'f{i}', os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        start = time.monotonic()
        try:
            os.close(os.open(b.path / f'f{i}', os.O_RDWR))
        except OSError as err:
            failed.append((i, err.errno))
        took.append((time.monotonic() - start) * 1000)
        os.close(own)
finally:
    for m in mounts:
        m.close()
    cluster.stop_all()
took.sort()
print(f'K397 other open: files {len(took)}, errors {len(failed)} {failed[:5]}, ms: median {took[len(took) // 2]:.1f}, '
      f'p99 {took[len(took) * 99 // 100]:.1f}, max {took[-1]:.1f}')
