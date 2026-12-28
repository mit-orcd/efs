#!/usr/bin/env python3
"""K549, the server's half: a member whose metadata store already holds two level 1 segments over one key range halts
both its groups at the start instead of serving from them. The pair is written by test_k549_pair_merge."""
import os, shutil, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k

root = Path(__file__).resolve().parents[1]
work = Path(tempfile.mkdtemp(prefix='efs-k549-halt-'))
env = dict(os.environ)
env['EFS_TRANSPORT'] = k.run_transport(env)
c = k.Cluster(work, 'k549', [1, 2, 3], env)
ok = False
try:
    for i in (1, 2, 3):
        c.start(i, join=1 if i > 1 else None)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members', timeout=120)
    c.wait_voters([1, 2, 3], lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    c.stop(3)
    kv = next((c.dir / 'n3').rglob('MANIFEST')).parent
    subprocess.run([str(root / 'tests/test_k549_pair_merge'), 'pair', str(kv)], check=True)
    c.start(3, join=1)
    c.wait_log(3, r'cover one key range')
    c.wait_log(3, r'INCOMPATIBLE')
    status = k.mgmt(env, 'raft-status', c.ep(3))[1]
    halted = [l for l in status.splitlines() if 'halted' in l]
    print('\n'.join(halted) or status, flush=True)
    assert len(halted) >= 2, 'member 3 serves from a store with an overlapping pair'
    c.stop(3)
    r = subprocess.run([str(root / 'efsd'), '--rebuild-kv', str(c.dir / 'n3')], env=env, capture_output=True, text=True,
                       timeout=120 * k.SLOW)
    print(f'efsd --rebuild-kv n3: rc={r.returncode} {r.stderr.strip().splitlines()[-1]}', flush=True)
    assert r.returncode == 0
    c.start(3, join=1)
    deadline = time.monotonic() + 120 * k.SLOW
    while not all(f'import installed group={g} ' in c.last_run(3) for g in (0, 2)):
        assert time.monotonic() < deadline, c.last_run(3)[-3000:]
        time.sleep(0.2)
    k.assert_replicas_identical(c, nodes=[1, 2, 3])     # the hand-made rows are gone: member 3 holds what 1 and 2 hold
    assert 'cover one key range' not in c.last_run(3), c.last_run(3)[-3000:]
    assert 'halted' not in k.mgmt(env, 'raft-status', c.ep(3))[1]
    ok = True
    print('K549 attach halt and rebuild: PASS')
finally:
    c.stop_all()
    if ok:
        shutil.rmtree(work, ignore_errors=True)
    else:
        print(f'kept: {work}', file=sys.stderr)
