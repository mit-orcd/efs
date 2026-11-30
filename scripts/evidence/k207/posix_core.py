#!/usr/bin/env python3
"""posix_core.py RESULTS: the POSIX core suite (tests/posix/posix_suite.py, 4 jobs, 30 s cases) on one private mount.

Three members, one mount, TCP. Writes the suite's table to RESULTS and exits with the suite's status. Run from the root
of a built tree.
"""
import os, subprocess, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / 'tests'))
from k33_daemons import Cluster, Mount, fuse_ok  # noqa: E402

results = str(Path(sys.argv[1]).resolve())
assert fuse_ok(), 'NOTRUN: FUSE unavailable'
work = Path(tempfile.mkdtemp(prefix='efs-k207-posix-', dir=os.environ.get('TMPDIR'))).resolve()
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
c = Cluster(work, 'k207posix', [1, 2, 3], env)
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_members([1, 2, 3], 3)
    m = Mount(c, 1, 'w', env=env)
    rc = subprocess.run([sys.executable, 'tests/posix/posix_suite.py', str(m.path), '--jobs', '4', '--timeout-s', '30',
                         '--results', results], env=env).returncode
finally:
    c.stop_all()
sys.exit(rc)
