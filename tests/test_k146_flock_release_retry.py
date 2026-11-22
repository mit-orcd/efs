#!/usr/bin/env python3
"""K146: the unlock that close sends fails once. Does the lock stay held after close returns?

One FUSE mount on three loopback daemons (tests/k33_daemons.py, the EFS_FAULTS efsd). fd2 is opened first, then fd1
takes flock(LOCK_EX) and is closed. The daemons refuse the first unlock request (EFS_FAULT_FLOCK_UN_FAIL_FILE: answered
with an error, not executed, so the mount has no proof and keeps the release as pending work). The test waits for the
daemon's line that it refused it and then asks for flock(fd2, LOCK_EX|LOCK_NB) at once. The invariant (K146): closing an
fd releases its flock before another fd's acquire is decided, so the acquire succeeds; EAGAIN means the lock outlived
close. Afterwards a second mount takes the lock too (the release did finish) and nothing stays held.

Usage: test_k146_flock_release_retry.py   (make test-long)"""
import errno, fcntl, os, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

with tempfile.TemporaryDirectory(prefix='efs-k146-', dir=os.environ.get('TMPDIR')) as w:
    work = Path(w)
    if not k.fuse_ok():
        print('NOTRUN: FUSE device or fusermount3 unavailable')
        sys.exit(3)
    gate = work / 'un-fail'
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    k.EFSD = k.root / 'tests/faults/efsd'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, extra_env={'EFS_FAULT_FLOCK_UN_FAIL_FILE': str(gate)})
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=30)
        m = k.Mount(c, 1, 'mnt')
        other = k.Mount(c, 2, 'other')
        p = m.path / 'f'
        p.write_bytes(b'x')
        fd2 = os.open(p, os.O_RDWR)
        fd1 = os.open(p, os.O_RDWR)
        fcntl.flock(fd1, fcntl.LOCK_EX)
        gate.write_text('')                 # arm: the next unlock request is refused once
        os.close(fd1)                       # FUSE release carries the unlock
        end = time.monotonic() + 30 * k.SLOW
        while 'refused an unlock' not in ''.join(c.log(i) for i in (1, 2, 3)):
            assert time.monotonic() < end, 'no daemon refused an unlock'
            time.sleep(0.005)
        try:
            fcntl.flock(fd2, fcntl.LOCK_EX | fcntl.LOCK_NB)
            got = 'acquired'
        except OSError as e:
            got = errno.errorcode.get(e.errno, str(e.errno))
        assert got == 'acquired', f'LOCK_EX after another fd closed: {got} (the lock outlived close)'
        fcntl.flock(fd2, fcntl.LOCK_UN)
        os.close(fd2)
        fd3 = os.open(other.path / 'f', os.O_RDWR)
        fcntl.flock(fd3, fcntl.LOCK_EX | fcntl.LOCK_NB)   # a second mount: nothing is left held anywhere
        fcntl.flock(fd3, fcntl.LOCK_UN)
        os.close(fd3)
        print('K146: the lock was released although the first unlock at close failed PASS')
    finally:
        c.stop_all()
