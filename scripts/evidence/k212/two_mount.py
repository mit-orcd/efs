#!/usr/bin/env python3
"""two_mount.py: tests/posix/posix_2client.py --local over two mounts of a private 3-member cluster. Run from the root
of a built tree; exit status is the suite's."""
import os, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
from k33_daemons import Cluster, Mount
work = Path(tempfile.mkdtemp(prefix='efs-k212p-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
c = Cluster(work, 'p2c', [1, 2, 3], env)
try:
    c.start(1)
    for i in (2, 3):
        c.start(i, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    a, b = Mount(c, 1, 'a'), Mount(c, 2, 'b')
    r = subprocess.run([sys.executable, 'tests/posix/posix_2client.py', '--local', str(a.path), str(b.path)], timeout=600)
    b.close()
    a.close()
finally:
    c.stop_all()
print('P2C rc', r.returncode)
