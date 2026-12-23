#!/usr/bin/env python3
"""K498: forming a cluster is a one-time act.

Three members form and member 1 is stopped. Its store is moved aside (an emptied drive) and it is started again with
the same line: it must end with exit 1 and name both ways out, and leave nothing that makes it a member. The one-time
step refuses a store that is in use, also one that lost only mdraft/ and still has its root marker.

Red before: the emptied first server comes up as the seed of a new cluster.
Needs the built efsd and efs-mgmt; EFS_STORE_ROOT set.
"""
import os, shutil, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k

env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
work = Path(tempfile.mkdtemp(prefix='efs-k498-init-', dir=os.environ.get('TMPDIR')))
c = k.Cluster(work, 'init', [1, 2, 3], env)
BOTH = ('--join', '--init-cluster')


def run(*args):
    """rc and output of one efsd that is expected to end; None when it is still running after 15 s."""
    try:
        p = subprocess.run([str(k.EFSD), *args, '--writers', '2', '--discovery-port', '0'], env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=15)
    except subprocess.TimeoutExpired as e:
        return None, (e.output or b'').decode(errors='replace')
    return p.returncode, p.stdout.decode(errors='replace')


try:
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1)
    c.wait_members([1, 2, 3], 3)
    c.stop(1)
    store, aside = c.dir / 'n1', c.dir / 'n1.aside'
    store.rename(aside)
    store.mkdir()
    rc, out = run(c.ep(1), str(store))
    assert rc is not None, 'the emptied first server came up:\n' + out[-1500:]
    assert rc == 1 and all(w in out for w in BOTH), f'exit {rc}:\n{out[-1500:]}'
    assert not (store / 'mdraft' / 'identity.bin').exists() and not (store / '.efs-engine').exists(), \
        'the refused start left an identity or a root marker'
    print('K498: an emptied first server does not start PASS')

    # an --init-cluster stopped between boot.bin and identity.bin: a plain start writes nothing, a retry works
    half = c.dir / 'half'
    env['EFS_FAULT_MEMBER_EXIT'] = 'before-identity'
    rc, out = run('--init-cluster', c.ep(1), str(half))
    del env['EFS_FAULT_MEMBER_EXIT']
    assert rc != 0 and (half / 'mdraft' / 'boot.bin').exists() and \
        not (half / 'mdraft' / 'identity.bin').exists(), f'fault not reached: {rc}\n{out[-800:]}'
    rc, out = run(c.ep(1), str(half))
    assert rc == 1 and '--init-cluster' in out and not (half / 'mdraft' / 'identity.bin').exists(), \
        f'plain start after a stopped init: exit {rc}:\n{out[-800:]}'
    rc, out = run('--init-cluster', c.ep(1), str(half))
    assert rc == 0, f'retry of a stopped --init-cluster: exit {rc}:\n{out[-800:]}'
    print('K498: a stopped --init-cluster leaves no identity and can be run again PASS')

    rc, out = run('--init-cluster', c.ep(1), str(aside))
    assert rc == 1, f'--init-cluster on a member store: exit {rc}:\n{out[-800:]}'
    shutil.rmtree(aside / 'mdraft')   # the metadata drive lost, the fragment drive kept
    rc, out = run('--init-cluster', c.ep(1), str(aside))
    assert rc == 1, f'--init-cluster on a used root: exit {rc}:\n{out[-800:]}'
    print('K498: --init-cluster refuses a store in use PASS')

    rc, out = run('--init-cluster', c.ep(1), str(store))
    assert rc == 0 and (store / 'mdraft' / 'identity.bin').exists(), f'--init-cluster: exit {rc}:\n{out[-800:]}'
    rc, out = run('--init-cluster', c.ep(1), str(store))
    assert rc == 1, f'a second --init-cluster: exit {rc}:\n{out[-800:]}'
    print('K498: --init-cluster works once PASS')
finally:
    c.stop_all()
