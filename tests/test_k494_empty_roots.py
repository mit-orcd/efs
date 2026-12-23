#!/usr/bin/env python3
"""K494: a member whose identity survives (--meta-storage) and whose storage roots are all empty (a drive not
mounted at boot) refuses to start and creates nothing there; a first start killed at each point still starts.

Three members on one host. Skips nothing: no mount is needed.
"""
import os, re, shutil, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

for b in (k.EFSD, k.MGMT):
    if not b.exists():
        sys.exit(f'{b} missing: run make first')
work = Path(tempfile.mkdtemp(prefix='efs-k494-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
c = k.Cluster(work, 'c', [1, 2, 3], env)
ARGS = {i: ('--meta-storage', str(c.dir / f'meta{i}')) for i in (1, 2, 3)}
REFUSED = r'holds a member of a formed cluster and no storage directory has a root marker'


def killed_at(i, point, join=None):
    """A first start that ends at `point` (EFS_FAULT_MEMBER_EXIT)."""
    c.start(i, join=join, args=ARGS[i], extra_env={'EFS_FAULT_MEMBER_EXIT': point})
    rc = c.wait_exit(i, timeout=60)
    assert rc == 86, f'member {i} at {point}: exit {rc}\n{c.log(i)[-1500:]}'


def refused(i, what):
    c.start(i, join=None if i == 1 else 1, args=ARGS[i], extra_env={'EFS_FAULT_UNUSED_EXIT': '1'})
    try:
        rc = c.wait_exit(i, timeout=20)
    except subprocess.TimeoutExpired:
        raise AssertionError(f'{what}: member {i} started\n{c.last_run(i)[-1500:]}')
    assert rc and re.search(REFUSED, c.last_run(i)), f'{what}: exit {rc}\n{c.last_run(i)[-1500:]}'
    assert str(c.dir / f'n{i}') in c.last_run(i), f'{what}: the line does not name the directory'


try:
    # A first start killed before its identity (seed and joiner) and before its first HELLO starts again.
    # the seed's identity is written by --init-cluster (K498): cut short there, the start's own run finishes it
    r = c.init_cluster(1, str(c.dir / 'n1'), ARGS[1], extra_env={'EFS_FAULT_MEMBER_EXIT': 'before-identity'})
    assert r.returncode == 86, f'--init-cluster at before-identity: exit {r.returncode}\n{r.stderr[-1500:]}'
    c.start(1, args=ARGS[1])
    c.wait_log(1, r'listening on ')
    killed_at(2, 'before-identity', join=1)
    killed_at(2, 'before-hello', join=1)
    c.start(2, join=1, args=ARGS[2])
    c.start(3, join=1, args=ARGS[3])
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members', run=False)
    c.wait_members([1, 2, 3], 3)
    for i in (2, 1):
        c.stop(i)
        root, aside = c.dir / f'n{i}', c.dir / f'n{i}.aside'
        root.rename(aside)
        root.mkdir()
        refused(i, 'an empty root')
        assert not list(root.iterdir()), f'member {i}: the refused start created {list(root.iterdir())}'
        # The path itself missing (a store below the mount point): not created either.
        gone = root / 'sub'
        argv = [str(k.EFSD)] + (['--join', c.ep(1), '--listen', c.ep(i)] if i != 1 else [c.ep(i)])
        p = subprocess.run(argv + [str(gone), '--writers', '2', '--discovery-port', str(c.disc_port), *ARGS[i]],
                           capture_output=True, text=True, env=env, timeout=20)
        assert p.returncode and re.search(REFUSED, p.stderr), f'missing path: exit {p.returncode}\n{p.stderr[-1500:]}'
        assert not gone.exists(), 'the refused start created the missing storage path'
        root.rmdir()
        aside.rename(root)
        c.start(i, join=None if i == 1 else 1, args=ARGS[i])
        c.wait_members([1, 2, 3], 3)
    c.stop_all()
    shutil.rmtree(work)
    print('PASS: K494 an old member does not start on empty storage directories; killed first starts do')
finally:
    c.stop_all()
