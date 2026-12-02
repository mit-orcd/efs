#!/usr/bin/env python3
"""K237: fsync() of a file whose multi-chunk write (one publication unit) is not whole yet waits for it, and returns 0.

One write() of three chunks is one unit. The PUT of its middle chunk is held (client hook EFS_FAULT_U1_HOLD, phase
`detached`, the same hold test_u1_flush_direct_mounted.py uses) for HOLD_S seconds, then released: for that time the unit
is not whole and no writer of the file is in a write(). fsync() from another thread must wait for the unit and return 0
once it is whole, with no `report-giveup` line. This shape is NOT red before the K237 fix (devel waits for an in-flight PUT
too, 1.03 s measured); it guards the wait. The spin the fix removes (a held unit, no writer, nothing flushing: sixteen
rounds in a few ms, then EBUSY) is not forceable with an existing hook; its red-before is the unit case in
tests/test_k171_held_unit_deadline.py (devel: change_slept 0, assertion fails).
Fault build (tests/faults/efsd, efs-fuse). Skipped (NOTRUN) without FUSE.
"""
import os, re, shutil, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, EFSD, MGMT, SLOW, Mount, fuse_ok, payload, place_leaders  # noqa: E402

import k33_daemons  # noqa: E402
k33_daemons.FUSE = k33_daemons.root / 'tests/faults/fullwait-client'  # write.c's fault hooks (EFS_FAULT_U1_HOLD)
for b in (EFSD, MGMT, k33_daemons.FUSE):
    if not b.exists():
        sys.exit(f'{b} missing: run make first')
if not fuse_ok():
    print('K237 again-wait: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
    sys.exit(0)
HOLD_S, CS = 1.0, 128 * 1024
work = Path(tempfile.mkdtemp(prefix='efs-k237-', dir=os.environ.get('TMPDIR')))
hold, fifo = work / 'hold', work / 'release'
os.mkfifo(fifo)
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
c = Cluster(work, 'c', [1, 2, 3], env)
fd = None
try:
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    place_leaders(c, 1)
    w = Mount(c, 1, 'w', env=dict(env, EFS_FAULT_U1_HOLD=str(hold)))
    fd = os.open(w.path / 'f', os.O_RDWR | os.O_CREAT, 0o644)
    hold.write_text(f'detached 1 {fifo}\n')
    data = payload('f', 3 * CS)
    assert os.pwrite(fd, data, 0) == len(data)
    ready = Path(str(fifo) + '.ready')
    end = time.time() + 20 * SLOW
    while not ready.exists() and time.time() < end:
        time.sleep(0.02)
    assert ready.exists(), 'the PUT of the middle chunk was never held'
    res = {}

    def sync():
        t = time.time()
        try:
            os.fsync(fd)
            res['rc'] = 0
        except OSError as e:
            res['rc'] = e.errno
        res['ms'] = (time.time() - t) * 1000

    th = threading.Thread(target=sync)
    th.start()
    time.sleep(HOLD_S)
    rfd = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
    os.write(rfd, b'R')
    th.join(30 * SLOW)
    log = w.text()
    assert res.get('rc') == 0, (res, [l for l in log.splitlines() if 'report-giveup' in l])
    assert res['ms'] >= HOLD_S * 1000 * 0.8, f'fsync returned before the unit was whole: {res}'
    assert 'report-giveup' not in log, 'a sync REPORT gave up'
    print(f"K237 again-wait: fsync waited {res['ms']:.0f} ms for the held unit and returned 0 PASS")
finally:
    if fd is not None:
        try:
            os.close(fd)
        except OSError:
            pass
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
