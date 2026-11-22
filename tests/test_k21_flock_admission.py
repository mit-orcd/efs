#!/usr/bin/env python3
"""K21: a flock admission refused for a full identity window (BUSY) is not contention.

One FUSE mount on three loopback daemons (tests/k33_daemons.py). The mount's EFS_FAULT_FLOCK_ADMIT_BUSY_FILE holds a
count: while it is above zero every non-blocking admission of a flock request is refused with BUSY, as when the
16-position window of 7 busy mounts is full (the K21 seven-client harness: flock(LOCK_EX|LOCK_NB) answered EAGAIN on a
file nobody held, and the release at close got BUSY and left the lock held).
 A: count 3, flock(LOCK_EX|LOCK_NB) on a fresh file succeeds and all three refusals were used (it waited for the window).
 B: fd2 open, fd1 takes LOCK_EX and is closed with count 2: the release at close is refused once; fd2's LOCK_EX|LOCK_NB
    that follows must succeed (it sends the pending release again, is refused once more, waits, and goes through).
Usage: test_k21_flock_admission.py   (make test-long)"""
import errno, fcntl, os, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

with tempfile.TemporaryDirectory(prefix='efs-k21-', dir=os.environ.get('TMPDIR')) as w:
    work = Path(w)
    if not k.fuse_ok():
        print('NOTRUN: FUSE device or fusermount3 unavailable')
        sys.exit(3)
    gate = work / 'admit-busy'
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    k.EFSD = k.root / 'tests/faults/efsd'
    c = k.Cluster(work, 'c', (1, 2, 3), env)

    def left():
        return int(gate.read_text() or 0) if gate.exists() else 0

    def take(fd):
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return 'acquired'
        except OSError as e:
            return errno.errorcode.get(e.errno, str(e.errno))
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=30)
        m = k.Mount(c, 1, 'mnt', env=dict(env, EFS_FAULT_FLOCK_ADMIT_BUSY_FILE=str(gate)))
        pa = m.path / 'a'
        pa.write_bytes(b'x')
        fd = os.open(pa, os.O_RDWR)
        gate.write_text('3\n')
        got = take(fd)
        assert got == 'acquired', f'A: LOCK_EX|LOCK_NB with the admission refused 3 times: {got}'
        assert left() == 0, f'A: {left()} refusals unused: the request did not wait for the window'
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
        pb = m.path / 'b'
        pb.write_bytes(b'x')
        fd2 = os.open(pb, os.O_RDWR)
        fd1 = os.open(pb, os.O_RDWR)
        fcntl.flock(fd1, fcntl.LOCK_EX)
        gate.write_text('2\n')
        os.close(fd1)                       # FUSE release carries the unlock; its admission is refused once
        end = time.monotonic() + 30 * k.SLOW
        while left() == 2:
            assert time.monotonic() < end, 'B: the release at close never asked for an admission'
            time.sleep(0.005)
        got = take(fd2)
        assert got == 'acquired', f'B: LOCK_EX|LOCK_NB after another fd closed, admission refused: {got}'
        fcntl.flock(fd2, fcntl.LOCK_UN)
        os.close(fd2)
        print('K21: a flock admission refused for a full window waits and goes through (A, B) PASS')
    finally:
        c.stop_all()
