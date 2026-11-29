#!/usr/bin/env python3
"""T4 standalone K41 capture; invoke only while holding the amd host lock."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import time

p = argparse.ArgumentParser()
p.add_argument('--src', type=Path, required=True)
p.add_argument('--out', type=Path, required=True)
p.add_argument('--sha', required=True)
a = p.parse_args()
assert socket.gethostname() == 'amd-395', 'T4 RDMA runs belong on amd'
owned = Path.home() / 'efs-t4'
assert owned in a.src.resolve().parents and owned in a.out.resolve().parents
assert not a.out.exists(), 'one directory per attempt'
a.out.mkdir(parents=True)
env = dict(os.environ, EFS_TRANSPORT='rdma', EFS_RDMA_DEV='rxe0',
           EFS_TEST_PORT_RANGE='18600-18699', EFS_K41_KEEP='1', MEMBER_PROOF='1')
identities = {}
for name in ('efsd', 'tests/faults/efsd', 'efs-fuse', 'efs-mgmt'):
    binary = a.src / name
    identities[name] = {'sha256': hashlib.sha256(binary.read_bytes()).hexdigest()}
    if name.endswith('efsd'):
        q = subprocess.run([str(binary), '--version'], capture_output=True, text=True)
        identities[name]['version'] = q.stdout + q.stderr
        assert q.returncode == 0 and a.sha[:12] in identities[name]['version']
(a.out / 'identity.json').write_text(json.dumps(dict(source=a.sha, binaries=identities), indent=2))
(a.out / 'uptime.txt').write_text(subprocess.check_output(['uptime'], text=True))
results = []
for i in range(1, 21):
    run = a.out / ('run-%02d' % i)
    run.mkdir()
    tmp = run / 'tmp'
    tmp.mkdir()
    started = time.time()
    with (run / 'console.log').open('w') as f:
        q = subprocess.run(['python3', 'tests/test_k41_packer_placement.py'], cwd=a.src,
                           env=dict(env, TMPDIR=str(tmp)), stdout=f, stderr=subprocess.STDOUT)
    results.append(dict(run=i, rc=q.returncode, seconds=time.time()-started,
                        started_unix=started, log=str(run / 'console.log')))
    (a.out / 'results.json').write_text(json.dumps(results, indent=2))
    print(json.dumps(results[-1]), flush=True)
    # Do not start another repetition on top of an unexpectedly surviving daemon.
    listing = subprocess.check_output(['ps', '-eo', 'pid=,args='], text=True)
    survivors = [line for line in listing.splitlines() if str(tmp) in line
                 and ('/efsd ' in line or '/efs-fuse ' in line)]
    if survivors:
        (run / 'survivors.txt').write_text('\n'.join(survivors)+'\n')
        raise RuntimeError('owned daemon survived; inspect and retire exact PIDs before continuing')
