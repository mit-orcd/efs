#!/usr/bin/env python3
"""Run tests/posix/posix_2client.py --local on two mounts of a 3-member cluster. cwd = built tree."""
import os, shutil, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
from k33_daemons import Cluster, Mount
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}; env['EFS_TRANSPORT'] = 'tcp'
work = Path(tempfile.mkdtemp(prefix='efs-p2-', dir=os.environ.get('TMPDIR')))
c = Cluster(work, 'p2', [1, 2, 3], env)
try:
    c.start(1)
    for i in (2, 3): c.start(i, join=1)
    for i in (1, 2, 3): c.wait_log(i, r'raft-host: formed: 3 members')
    A = Mount(c, 1, 'a'); B = Mount(c, 2, 'b')
    rc = subprocess.run([sys.executable, 'tests/posix/posix_2client.py', '--local', str(A.path), str(B.path),
                         '--results', str(Path.cwd().parent / f'posix2-{Path.cwd().name}.results')], timeout=900).returncode
    print('posix_2client rc', rc)
    A.close(); B.close()
finally:
    c.stop_all(); shutil.rmtree(work, ignore_errors=True)
