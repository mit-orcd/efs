#!/usr/bin/env python3
"""Concurrent repeated raft-mkfs on the group-0 leader of a formed cluster: each request runs the
formation again (writes the host's salt) while the others read it. Meant for `make tsan-check`."""
import os, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, MGMT, place_leaders  # noqa: E402

env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
c = Cluster(Path(tempfile.mkdtemp(prefix='efs-mkfs-race-', dir=os.environ.get('TMPDIR'))), 'race', [1, 2, 3], env)
try:
    c.start(1)
    c.wait_log(1, r'node 1 listening on ')
    c.start(2, join=1)
    c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    place_leaders(c, 1)
    ps = [subprocess.Popen([str(MGMT), 'raft-mkfs', c.ep(1)], env=c.env, text=True,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT) for _ in range(8)]
    got = [(p.communicate(timeout=60)[0], p.returncode) for p in ps]
    assert all(rc == 0 for _, rc in got), got
    print('mkfs salt race: 8 concurrent repeated formations answered PASS')
finally:
    c.stop_all()
