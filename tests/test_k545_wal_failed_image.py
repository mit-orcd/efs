#!/usr/bin/env python3
"""K545: a member asked for a metadata image whose KV WAL fails under the import (fault build, three efsd, no mount).
It must never say raft-status value 2 ("entry or row it cannot apply"): the drive is the cause. With the drive back and
efsd restarted it must take an image and serve again."""
import os, re, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k

work = Path(tempfile.mkdtemp(prefix='efs-k545-img-', dir=os.environ.get('TMPDIR')))
env = dict(os.environ)
env['EFS_TRANSPORT'] = k.run_transport(env)
fail = work / 'walfail'
c = k.Cluster(work, 'k545img', [1, 2, 3], env)
ok = False
try:
    for i in (1, 2, 3):
        c.start(i, join=1 if i > 1 else None,
                extra_env={'EFS_FAULT_KV_WAL_FAIL_FILE': str(fail)} if i == 3 else None)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members', timeout=120)
    c.wait_voters([1, 2, 3], lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 1)

    fail.touch()                                   # every WAL barrier of member 3 fails from here
    rc, out = k.mgmt(env, 'raft-resync', c.ep(3), '0')
    assert rc == 0, out
    seen = ''
    end = time.monotonic() + 30
    while time.monotonic() < end:
        rc, seen = k.mgmt(env, 'raft-status', c.ep(3))
        assert 'entry or row it cannot apply' not in seen, seen
        if 'halted' in seen:
            break
        time.sleep(0.2)
    print('\n'.join(l for l in seen.splitlines() if 'halted' in l), flush=True)
    print('\n'.join(l for l in c.last_run(3).splitlines() if 'raft-snap' in l or 'INCOMPATIBLE' in l)[-1200:], flush=True)
    assert 'halted' in seen and ('restart efsd' in seen or 'rebuild' in seen), seen
    asked = 'raft-snap: import' in c.last_run(3)
    print(f'[k545] an image reached member 3 before the restart: {asked}', flush=True)

    fail.unlink()
    c.stop(3)
    c.restart(3)
    end = time.monotonic() + 60
    while True:
        rc, seen = k.mgmt(env, 'raft-status', c.ep(3))
        if rc == 0 and 'halted' not in seen:
            break
        assert time.monotonic() < end, seen + c.last_run(3)[-2000:]
        time.sleep(0.2)
    k.assert_replicas_identical(c, nodes=[1, 2, 3])
    print('\n'.join(l for l in c.last_run(3).splitlines() if 'raft-snap' in l)[-600:], flush=True)
    print('K545 failed WAL under an import, then a working drive: PASS', flush=True)
    ok = True
finally:
    fail.unlink(missing_ok=True)
    c.stop_all()
    if not ok:
        print(f'kept: {work}', flush=True)
