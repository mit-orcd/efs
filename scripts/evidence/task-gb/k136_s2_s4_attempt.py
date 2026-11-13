#!/usr/bin/env python3
"""K136 S2 / S4 targeted reproduction attempts (docs/status/2026-11/k136-apply-cross-group-read-20261113.md).
  TMPDIR=<dir> k136_s2_s4_attempt.py s2 [ITERATIONS]   hashed directory: cross-directory rename of a name racing an
                                                         unlink of it, member n3 holding every txn apply (existing
                                                         hook EFS_FAULT_TXN_APPLY_FILE) so the other group's PREPARE
                                                         lands late there
  TMPDIR=<dir> k136_s2_s4_attempt.py s4                a client's session fence while n3's put-session certificate
                                                         directory is unwritable (local-disk failure of FENCE_LOC)
Both finish with assert_replicas_identical on the three members and print `RESULT identical` or the differing kinds
(raised as an AssertionError). The daemon logs stay in the kept work directory."""
import os, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

mode = sys.argv[1]
iters = int(sys.argv[2]) if len(sys.argv) > 2 else 60
work = Path(tempfile.mkdtemp(prefix=f'k136{mode}-', dir=os.environ['TMPDIR']))
env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
env['EFS_TRANSPORT'] = 'tcp'
env['EFS_FAULT_DIR_SPREAD_MIN'] = '4'
hold = work / 'hold'
c = k.Cluster(work, 'c', (1, 2, 3), env)
try:
    for n in (1, 2, 3):
        c.start(n, join=None if n == 1 else 1,
                extra_env={'EFS_FAULT_TXN_APPLY_FILE': str(hold)} if n == 3 and mode == 's2' else None)
    c.wait_voters((1, 2, 3), lambda n, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 1, groups=(0, 2), timeout=15)
    m = k.Mount(c, 1, 'ma')
    if mode == 's2':
        d, e = m.path / 'd', m.path / 'e'
        d.mkdir(); e.mkdir()
        for i in range(16):
            (d / f'seed{i}').write_text('x')
        time.sleep(25)                       # the spread drain moves the names to the hashed shards
        res = {'rename_ok': 0, 'rename_err': 0, 'unlink_ok': 0, 'unlink_err': 0}
        for i in range(iters):
            p = d / f'x{i}'
            p.write_text('y')
            hold.touch()
            def ren():
                try: os.rename(p, e / f'x{i}'); res['rename_ok'] += 1
                except OSError: res['rename_err'] += 1
            def unl():
                try: os.unlink(p); res['unlink_ok'] += 1
                except OSError: res['unlink_err'] += 1
            t = [threading.Thread(target=ren), threading.Thread(target=unl)]
            [x.start() for x in t]; [x.join() for x in t]
            time.sleep(1.0)
            hold.unlink()
            time.sleep(1.5)
        print('S2 outcomes', res, flush=True)
    else:
        for i in range(6):
            mm = k.Mount(c, 1, f'mb{i}')
            if i == 1:
                for q in (c.dir / 'n3').rglob('put-session'):
                    q.chmod(0o500)           # certificates cannot be created or replaced on n3
            (mm.path / f'f{i}').write_bytes(os.urandom(300000))
            mm.close()                       # unmount: the session is fenced (FENCE_LOC on every member)
        time.sleep(10)
        for q in (c.dir / 'n3').rglob('put-session'):
            q.chmod(0o700)
    m.close()
    for g in (0, 2):
        print('applied', g, {i: (d := k.kv_digest(c, i, g)) and d['applied'] for i in (1, 2, 3)}, flush=True)
    k.assert_replicas_identical(c)
    print('RESULT identical')
finally:
    c.stop_all()
    print('kept', work)
