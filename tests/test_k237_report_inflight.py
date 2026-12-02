#!/usr/bin/env python3
"""K237 (i): two threads of ONE mount, one multi-chunk file. Thread 1 writes the unit and calls fsync(); its synchronous
REPORT is held in flight (client hook EFS_FAULT_U1_HOLD `reply 1`: the answer of the REPORT that carries chunk 1 is held before the client acts). Thread 2 then calls fsync() (mode `sync`) or writes into the same unit and then calls
fsync() (mode `write`) while the REPORT is in flight. POSIX: both fsync() calls return 0 once their data is stored, and
neither may fail with EBUSY/EIO after a few ms. Prints each thread's rc and ms and the `report-giveup` lines.
Fault build (tests/faults/efsd, fullwait-client). Skipped (NOTRUN) without FUSE. Usage: test_k237_report_inflight.py [sync|write] [R|L]
"""
import os, shutil, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, EFSD, MGMT, SLOW, Mount, fuse_ok, payload, place_leaders  # noqa: E402

import k33_daemons  # noqa: E402
k33_daemons.FUSE = k33_daemons.root / 'tests/faults/fullwait-client'
for b in (EFSD, MGMT, k33_daemons.FUSE):
    if not b.exists():
        sys.exit(f'{b} missing: run make first')
if not fuse_ok():
    print('K237 report-inflight: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
    sys.exit(0)
mode = sys.argv[1] if len(sys.argv) > 1 else 'sync'
HOLD_S, CS = 1.5, 128 * 1024
REL = (sys.argv[2] if len(sys.argv) > 2 else 'R').encode()  # L: the held answer is treated as lost
work = Path(tempfile.mkdtemp(prefix='efs-k237r-', dir=os.environ.get('TMPDIR')))
hold, fifo = work / 'hold', work / 'release'
os.mkfifo(fifo)
hold.write_text(f'reply 1 {fifo}\n')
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
    res = {}
    started = threading.Event()

    def one():
        assert os.pwrite(fd, payload('f', 3 * CS), 0) == 3 * CS
        started.set()
        t = time.time()
        try:
            os.fsync(fd)
            res['t1'] = (0, (time.time() - t) * 1000)
        except OSError as e:
            res['t1'] = (e.errno, (time.time() - t) * 1000)

    def two():
        ready = Path(str(fifo) + '.ready')
        end = time.time() + 20 * SLOW
        while not ready.exists() and time.time() < end:
            time.sleep(0.01)
        assert ready.exists(), 'no REPORT answer was held'
        t = time.time()
        try:
            if mode == 'write':
                os.pwrite(fd, payload('g', 3 * CS), 0)
            os.fsync(fd)
            res['t2'] = (0, (time.time() - t) * 1000)
        except OSError as e:
            res['t2'] = (e.errno, (time.time() - t) * 1000)

    ts = [threading.Thread(target=one), threading.Thread(target=two)]
    for t in ts:
        t.start()
    ts[1].join(HOLD_S)  # thread 2 gets HOLD_S with the answer held; then the answer is released
    rfd = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
    os.write(rfd, REL)
    for t in ts:
        t.join(60 * SLOW)
    log = w.text()
    print('K237 report-inflight', mode, res)
    for l in log.splitlines():
        if 'report-giveup' in l or 'fault-report-slow' in l:
            print(l)
    assert res.get('t2', (1,))[0] == 0 and (REL == b'L' or res.get('t1', (1,))[0] == 0), res
    print('K237 report-inflight', mode, 'PASS')
finally:
    if fd is not None:
        try:
            os.close(fd)
        except OSError:
            pass
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
