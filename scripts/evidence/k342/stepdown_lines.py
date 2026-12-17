# K371: five operator step-downs inside a few seconds; count the leader-exit lines the members print.
# Usage: EFS_STORE_ROOT=... TMPDIR=... python3 stepdown_lines.py SOURCE_TREE
from pathlib import Path
import os, sys, tempfile, time
root = Path(sys.argv[1]); sys.path.insert(0, str(root / 'tests'))
import k33_daemons as k
env = {key: v for key, v in os.environ.items() if not key.startswith('EFS_FAULT_')}
cluster = k.Cluster(Path(tempfile.mkdtemp(prefix='efs-k371-')), 'cluster', (1, 2, 3), env)
for n in (1, 2, 3):
    cluster.start(n, join=None if n == 1 else 1)
cluster.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})

def step_down():   # a member's view of the leader can be stale: ask each until the leader itself takes it
    end = time.time() + 30
    while time.time() < end:
        for n in (1, 2, 3):
            if 'rc=0' in k.mgmt(env, 'raft-step-down', cluster.ep(n), '0')[1]:
                return
        time.sleep(0.1)
    raise AssertionError('no leader to step down')

t0 = time.time()
for _ in range(5):
    step_down()
time.sleep(1)
lines = [l for n in (1, 2, 3) for l in cluster.log(n).splitlines() if 'group=0 leader steps down' in l]
print('step-downs=5 seconds=%.1f exit_lines=%d' % (time.time() - t0, len(lines)))
print(lines[-1][:200] if lines else '')
