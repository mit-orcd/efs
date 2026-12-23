#!/usr/bin/env python3
"""K498: what efs-mgmt shows when the old members' leader has a member that takes every raft frame and drops it.

Run from a built tree (efsd, efs-fuse, efs-mgmt), with EFS_STORE_ROOT, EFS_MOUNT_ROOT and TMPDIR set:
    python3 scripts/evidence/k498/status_show.py
On devel, wait for 'raft-host: up ' instead of 'takes no raft message' (devel logs no drop line).
An observation, not a test: it prints and always passes. The store it leaves is named on the last line.
"""
import os, re, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k

env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
work = Path(tempfile.mkdtemp(prefix='efs-k498s-', dir=os.environ.get('TMPDIR')))
c = k.Cluster(work, 'k498s', [1, 2, 3], env)


def show(tag):
    for cmd, i in (('status', 2), ('raft-status', 2), ('raft-status', 3), ('raft-status', 1)):
        rc, out = k.mgmt(c.env, cmd, c.ep(i))
        print(f'--- [{tag}] efs-mgmt {cmd} member {i} rc={rc}\n{out.rstrip()}', flush=True)


try:
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    m = k.Mount(c, 2, 'm0', env=env)
    for n in range(100):
        os.mkdir(m.path / f'before{n}')
    m.close()
    for i in (1, 2, 3):
        c.stop(i)
    (c.dir / 'n1').rename(c.dir / 'n1.aside')
    c.start(2, join=1)
    c.start(3, join=1)
    c.start(1)
    c.wait_log(1, 'takes no raft message', timeout=60)
    time.sleep(15)
    show('empty seed up, 15 s')

    def tries(tag):
        m = k.Mount(c, 2, 'm-' + tag, env=env)
        print(f'[{tag}] listing before*: {len([x for x in os.listdir(m.path) if x.startswith("before")])}', flush=True)
        for n in range(3):
            t = time.monotonic()
            try:
                os.mkdir(m.path / f'{tag}{n}')
                said = 'ok'
            except OSError as e:
                said = f'errno {e.errno} {os.strerror(e.errno)}'
            print(f'[{tag}] mkdir {n}: {said} after {time.monotonic() - t:.1f} s', flush=True)

    tries('swallowing')
    show('after the mkdirs')
    c.stop(1)
    tries('stopped')
    show('member 1 stopped')
finally:
    c.stop_all()
    print('evidence', c.dir)
