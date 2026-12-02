#!/usr/bin/env python3
"""K237: fsync() of a file whose multi-chunk write (one publication unit) is not whole yet waits for it, and returns 0.

One write() of three chunks is one unit. The PUT of its middle chunk is held (client hook EFS_FAULT_U1_HOLD, phase
`detached`, the same hold test_u1_flush_direct_mounted.py uses) for HOLD_S seconds, then released: for that time the unit
is not whole and no writer of the file is in a write(). fsync() from another thread must wait for the unit and return 0
once it is whole. Before the fix the sync REPORT's held-unit round went round sixteen times in a few ms without waiting
and fsync() returned EBUSY (`report-giveup ... run_ended_again=1 answer_member=0 applied=0`).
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
    print('held:', ready.exists())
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
    print('fsync', res)
    log = w.text()
    print('\n'.join(l for l in log.splitlines() if re.search(r'report-giveup|report-sync-fail|u1-', l)))
finally:
    if fd is not None:
        try:
            os.close(fd)
        except OSError:
            pass
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
