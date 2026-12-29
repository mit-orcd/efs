#!/usr/bin/env python3
"""K146: the unlock that close sends fails once. Does the lock stay held after close returns?

One FUSE mount plus a second mount on three loopback daemons (tests/k33_daemons.py, the EFS_FAULTS efsd). The daemons
refuse one unlock request when armed (EFS_FAULT_FLOCK_UN_FAIL_FILE: answered with an error, not executed, so the mount
has no proof and keeps the release as pending work).
 S1 (the drain is the only path): the first mount's retry worker is held (EFS_FAULT_OPEN_RETRY_HOLD_FILE). fd2 is open,
    fd1 takes flock(LOCK_EX) and is closed with the unlock refused. The test waits for the daemon's line that it refused
    it; then, before fd2 asks, the second mount's LOCK_EX|LOCK_NB answers EAGAIN (the lock is still on the server: the
    precondition). flock(fd2, LOCK_EX|LOCK_NB) must succeed: an fd's acquire sends the pending release of another fd first.
    Afterwards the second mount takes the lock too (nothing is left held).
 S2 (the worker): hold lifted, the same on a new file, but nobody asks: the second mount's LOCK_EX|LOCK_NB, retried every
    20 ms, must succeed within BOUND seconds of close returning (the retry worker sent the release; the bound is its
    100 ms sleep plus one pass of at most 1 s), and the time is printed.
Usage: test_k146_flock_release_retry.py   (make test-long)"""
import errno, fcntl, os, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

BOUND = 3.0

with tempfile.TemporaryDirectory(prefix='efs-k146-', dir=os.environ.get('TMPDIR')) as w:
    work = Path(w)
    if not k.fuse_ok():
        print('NOTRUN: FUSE device or fusermount3 unavailable')
        sys.exit(3)
    gate, hold = work / 'un-fail', work / 'hold'
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = k.run_transport(env)
    k.EFSD = k.root / 'tests/faults/efsd'
    k.FUSE = k.root / 'tests/faults/flock-client'  # the client with the flock hooks; efs-fuse has none
    if not k.FUSE.exists():
        print('NOTRUN: needs tests/faults/flock-client (make tests/faults/flock-client)')
        sys.exit(3)
    c = k.Cluster(work, 'c', (1, 2, 3), env)

    def refusals():
        return sum(c.log(i).count('refused an unlock') for i in (1, 2, 3))

    def take(fd):
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return 'acquired'
        except OSError as e:
            return errno.errorcode.get(e.errno, str(e.errno))

    def close_with_refused_unlock(path):
        """fd1 locks and is closed while the next unlock is refused; returns fd2 (open before the lock)."""
        fd2 = os.open(path, os.O_RDWR)
        fd1 = os.open(path, os.O_RDWR)
        fcntl.flock(fd1, fcntl.LOCK_EX)
        before = refusals()
        gate.write_text('')                 # arm: the next unlock request is refused once
        os.close(fd1)                       # FUSE release carries the unlock
        end = time.monotonic() + 30 * k.SLOW
        while refusals() == before:
            assert time.monotonic() < end, 'no daemon refused an unlock'
            time.sleep(0.005)
        return fd2
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, extra_env={'EFS_FAULT_FLOCK_UN_FAIL_FILE': str(gate)})
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=30)
        m = k.Mount(c, 1, 'mnt', env=dict(env, EFS_FAULT_OPEN_RETRY_HOLD_FILE=str(hold)))
        other = k.Mount(c, 2, 'other')
        for n in ('f', 'g'):
            (m.path / n).write_bytes(b'x')
        hold.write_text('')
        fd2 = close_with_refused_unlock(m.path / 'f')
        fd3 = os.open(other.path / 'f', os.O_RDWR)
        assert take(fd3) == 'EAGAIN', 'S1: the second mount got the lock although the release was refused (nothing pending?)'
        got = take(fd2)
        assert got == 'acquired', f'S1: LOCK_EX after another fd closed: {got} (the lock outlived close)'
        fcntl.flock(fd2, fcntl.LOCK_UN)
        os.close(fd2)
        assert take(fd3) == 'acquired', 'S1: a second mount cannot take the lock after the release'
        fcntl.flock(fd3, fcntl.LOCK_UN)
        os.close(fd3)
        hold.unlink()
        fd2 = close_with_refused_unlock(m.path / 'g')   # fd2 stays open: the row's last close would send the release itself
        t0 = time.monotonic()
        fd3 = os.open(other.path / 'g', os.O_RDWR)
        while take(fd3) != 'acquired':
            assert time.monotonic() - t0 < BOUND, f'S2: the lock was still held {BOUND} s after close returned'
            time.sleep(0.02)
        took = time.monotonic() - t0
        os.close(fd3)
        os.close(fd2)
        print(f'K146: the lock was released although the first unlock at close failed (drain S1, worker S2 in {took:.2f} s) PASS')
    finally:
        c.stop_all()
