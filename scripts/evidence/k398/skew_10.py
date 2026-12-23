#!/usr/bin/env python3
"""K398/1.0.1: 1.0 and the tree refuse each other at the declaration, mounts and joining servers, with nothing written.

EFS_OLD_DIR names a built checkout of v1.0.0-alpha. Run from the repository root:
EFS_OLD_DIR=... python3 scripts/evidence/k398/skew_10.py
"""
import os, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k

old = Path(os.environ['EFS_OLD_DIR']).resolve()
new = k.EFSD, k.FUSE, k.MGMT
olds = old / 'efsd', old / 'efs-fuse', old / 'efs-mgmt'
env = {key: val for key, val in os.environ.items() if not key.startswith(('EFS_FAULT_', 'EFS_OLD_'))}
work = Path(tempfile.mkdtemp(prefix='efs-k398-skew-', dir=os.environ.get('TMPDIR'))).resolve()
clusters = []


def use(bins):
    k.EFSD, k.FUSE, k.MGMT = bins


def said(c, i=1):
    return [l[25:] for l in c.log(i).splitlines() if 'protocol' in l and ('refus' in l or 'declaration' in l)][:3]


def run(server, other, name):
    use(server)
    c = k.Cluster(work, name, [1, 2, 3, 4], env)
    clusters.append(c)
    c.start(1, init=server == new)  # K498: 1.0 founds a cluster by a plain first start
    c.start(2, join=1)
    c.start(3, join=1)
    c.wait_members([1, 2, 3], 3)
    m = None
    due = time.monotonic() + 60
    while (got := k.mgmt(env, 'raft-mkfs', c.ep(1)))[0] != 0 and time.monotonic() < due:
        time.sleep(0.5)
    print(name, 'mkfs', got[0], str(got[1]).strip()[-200:])
    use(other)
    try:
        m = k.Mount(c, 1, 'other')
        print(name, 'MOUNTED (wrong)')
        m.close()
    except AssertionError as e:
        lines = str(e).splitlines()[1:]
        print(name, 'mount refused; mount says:', [l[25:] for l in lines if 'starting export' not in l][-4:])
    print(name, 'server says:', said(c))
    before = k.mgmt(env, 'raft-status', c.ep(1))[1]
    c.start(4, join=1)
    time.sleep(8)
    print(name, 'joiner alive:', c.alive(4), 'joiner says:', said(c, 4))
    print(name, 'joiner tail:', c.log(4).splitlines()[-2:])
    print(name, 'server says after join:', said(c)[-2:])
    use(server)
    print(name, 'status:', str(k.mgmt(env, 'raft-status', c.ep(1))[1])[:300])
    print(name, 'joiner store:', sorted(str(p.relative_to(c.dir / 'n4')) for p in (c.dir / 'n4').rglob('*'))[:12])


try:
    run(new, olds, 'tree-server')
    run(olds, new, 'ten-server')
finally:
    for c in clusters:
        c.stop_all()
