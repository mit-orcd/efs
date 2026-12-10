"""First mount of a fresh three-member cluster, N times: count "cluster not formed" exits. Run from a built tree."""
import shutil, sys, tempfile, os
from pathlib import Path
sys.path.insert(0, 'tests')
import k33_daemons as k

n, failed, other = int(sys.argv[1]), 0, 0
env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
for i in range(n):
    work = Path(tempfile.mkdtemp(prefix='efs-first-mount-'))
    c = k.Cluster(work, 'cluster', [1, 2, 3], env)
    try:
        for node in (1, 2, 3):
            c.start(node, join=None if node == 1 else 1)
        c.wait_members([1, 2, 3], 3)
        k.Mount(c, 1, 'm')
    except AssertionError as e:
        if 'cluster not formed' in str(e):
            failed += 1
            print(f'{i}: cluster not formed', flush=True)
        else:
            other += 1
            print(f'{i}: {str(e)[-600:]}', flush=True)
    finally:
        c.stop_all()
        shutil.rmtree(c.dir.resolve(), ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)
    if (i + 1) % 25 == 0:
        print(f'{i + 1} first mounts: {failed} not formed, {other} other', flush=True)
print(f'DONE {n} first mounts: {failed} not formed, {other} other', flush=True)
