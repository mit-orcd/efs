#!/usr/bin/env python3
"""K670: efs-bench in its network mode must not end with BENCH_OK when no chunk was moved.

Three servers on loopback; efs-bench <seed> --time 3 --workers 1 against a port where nothing listens.
Wanted: no line BENCH_OK, a line BENCH_FAIL, exit code not 0.
"""
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k

ROOT = Path(__file__).resolve().parents[1]
k.EFSD = ROOT / 'efsd'  # the production daemon, as tests/test_bench_published.py starts it
env = {key: value for key, value in os.environ.items() if not key.startswith('EFS_')}
env['EFS_TRANSPORT'] = 'tcp'
work = Path(tempfile.mkdtemp(prefix='efs-k670-', dir=os.environ.get('TMPDIR')))
c = k.Cluster(work, 'bench', [1, 2, 3], env)

def dead_port():
    # A port inside the range the run gives (EFS_EVIDENCE_PORTS), or any free one, held bound but not listening,
    # so nothing listens there and no other program takes the number meanwhile.
    port, sock = k.claim_port('127.0.0.1')
    return port, sock

try:
    c.start(1, quota='1G')
    c.start(2, join=1, quota='1G')
    c.start(3, join=1, quota='1G')
    c.wait_members((1, 2, 3), 3)
    c.wait_voters((1, 2, 3), lambda n, v: k.voters_ok(n, v, 3))
    port, held = dead_port()
    cmd = [str(ROOT / 'efs-bench'), f'127.0.0.1:{port}', '--time', '3', '--workers', '1']
    r = subprocess.run(cmd, env=env, text=True, capture_output=True, timeout=120)
    held.close()
    print('$', ' '.join(cmd), '\nexit', r.returncode, '\n', r.stdout, r.stderr, flush=True)
    lines = r.stdout.splitlines()
    ok = [l for l in lines if l.startswith('BENCH_OK')]
    fail = [l for l in lines if l.startswith('BENCH_FAIL')]
    assert not ok, 'efs-bench printed BENCH_OK although no chunk was moved: ' + ' | '.join(ok)
    assert fail, 'efs-bench printed no BENCH_FAIL line'
    assert r.returncode != 0, 'efs-bench exited 0 although no chunk was moved'
    print('K670: network mode against a port where nothing listens ends with BENCH_FAIL and a nonzero exit PASS', flush=True)
finally:
    print('K670 fixture:', work, flush=True)
    for i, proc in list(c.procs.items()):
        if proc.poll() is None:
            proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=60)
    c.stop_all()
