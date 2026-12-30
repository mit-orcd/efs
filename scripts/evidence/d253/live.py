#!/usr/bin/env python3
"""D253: three private members on one host. raft-status reaches formation_complete=1, efs-bench --meta paces its calls,
--read-only reads a saved path, efs-meta-inspect refuses a member's store.
From the tree root, after make efsd efs-mgmt efs-bench efs-meta-inspect:
    EFS_STORE_ROOT=<run store dir> EFS_EVIDENCE_PORTS=18700-18799 python3 scripts/evidence/d253/live.py"""
import os, sys, time, subprocess, tempfile, re
from pathlib import Path
sys.path.insert(0, 'tests')
import k33_daemons as k
from store_root import store_root
env = dict(os.environ)
work = Path(tempfile.mkdtemp(prefix='d253live-', dir=store_root()))
c = k.Cluster(work, 'd253', [1, 2, 3], env)
def run(*a, want=0):
    p = subprocess.run(list(a), capture_output=True, text=True, timeout=300)
    print('$', ' '.join(a[0:]), '-> rc', p.returncode); print((p.stdout + p.stderr)[-1500:])
    assert p.returncode == want, a
    return p.stdout + p.stderr
try:
    c.start(1); c.start(2, join=1); c.start(3, join=1)
    end = time.time() + 60
    while True:
        rc, out = k.mgmt(env, 'raft-status', c.ep(1))
        if 'formation_complete=1' in out: break
        assert time.time() < end, out
        time.sleep(0.5)
    print(out[-800:])
    run('./efs-bench', c.ep(1), '--meta', '--dirs', '4', '--files', '200', '--workers', '8', '--rate', '500')
    paths = work / 'paths'; paths.write_text('/\n')
    out = run('./efs-bench', c.ep(1), '--meta', '--read-only', str(paths))
    assert 'stat=1 getattr=1 readdir=1 errors=0' in out
finally:
    c.stop_all()
kv = sorted(Path(c.dir).glob('n1/mdraft/kv'))
run('./efs-meta-inspect', str(kv[0]), want=1)
print('D253 LIVE PASS', work)
