#!/usr/bin/env python3
"""K21: a flock admission refused for a full identity window (BUSY) is not contention.

One FUSE mount on three loopback daemons (tests/k33_daemons.py). The mount's EFS_FAULT_FLOCK_ADMIT_BUSY_FILE holds a
count: while it is above zero every non-blocking admission of a flock request is refused with BUSY, as when the
16-position window of 7 busy mounts is full (the K21 seven-client harness: flock(LOCK_EX|LOCK_NB) answered EAGAIN on a
file nobody held, and the release at close got BUSY and left the lock held).
 A: count 3, flock(LOCK_EX|LOCK_NB) on a fresh file succeeds and all three refusals were used (it waited for the window).
 C: a blocking flock(LOCK_EX) of one fd waits for a lock another mount holds; flock(LOCK_EX|LOCK_NB) of the same fd from a
    second thread gets EAGAIN at once (its BUSY is the blocked request of its own owner, not a full window: no waiting).
    A LOCK_UN of that fd while its LOCK_EX is blocked holds nothing: it answers 0 and owes no release (K162); once the
    other mount lets go the blocked LOCK_EX is granted and a second fd of the file gets EAGAIN: the lock stays held.
 D: the owner holds LOCK_SH, another mount also holds LOCK_SH, an upgrade (blocked LOCK_EX of another thread) is in flight:
    LOCK_UN answers EAGAIN (something is held, so it is refused, not a no-op) and owes nothing; after the grant a second
    fd still gets EAGAIN.
 B: fd2 open, fd1 takes LOCK_EX and is closed with count 2: the release at close is refused once; fd2's LOCK_EX|LOCK_NB
    that follows must succeed (it sends the pending release again, is refused once more, waits, and goes through).
Usage: test_k21_flock_admission.py   (make test-long)"""
import errno, fcntl, os, sys, tempfile, threading, time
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
    env['EFS_TRANSPORT'] = k.run_transport(env)
    k.EFSD = k.root / 'tests/faults/efsd'
    k.FUSE = k.root / 'tests/faults/flock-client'  # the client with the flock hooks; efs-fuse has none
    if not k.FUSE.exists():
        print('NOTRUN: needs tests/faults/flock-client (make tests/faults/flock-client)')
        sys.exit(3)
    c = k.Cluster(work, 'c', (1, 2, 3), env)

    def left():
        return int(gate.read_text() or 0) if gate.exists() else 0

    def waiting(i):
        try:
            return int((work / f'w{i}').read_text().splitlines()[0].split('=')[1])
        except FileNotFoundError:
            return 0

    def take(fd):
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return 'acquired'
        except OSError as e:
            return errno.errorcode.get(e.errno, str(e.errno))
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, extra_env={'EFS_FAULT_LOCK_WAITERS_FILE': str(work / f'w{i}')})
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
        other = k.Mount(c, 2, 'other')
        pc = m.path / 'c'
        pc.write_bytes(b'x')
        held = os.open(other.path / 'c', os.O_RDWR)
        fcntl.flock(held, fcntl.LOCK_EX)
        fd = os.open(pc, os.O_RDWR)
        blocked = threading.Thread(target=fcntl.flock, args=(fd, fcntl.LOCK_EX))
        blocked.start()
        end = time.monotonic() + 30 * k.SLOW
        while not any(waiting(i) for i in (1, 2, 3)):   # the blocking request is queued on the server
            assert time.monotonic() < end, 'C: the blocking flock never queued'
            time.sleep(0.005)
        t0 = time.monotonic()
        got = take(fd)
        took = time.monotonic() - t0
        assert blocked.is_alive(), 'C: the blocking flock returned although the other mount holds the lock'
        assert got == 'EAGAIN' and took < 5 * k.SLOW, f'C: LOCK_EX|LOCK_NB of the fd with a blocked request: {got} after {took:.2f} s'
        try:                                # K162: nothing is held yet, so the unlock is a no-op and owes no release
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError as e:
            raise AssertionError(f'C: LOCK_UN of an fd whose LOCK_EX is still blocked: {errno.errorcode.get(e.errno, e.errno)}')
        fcntl.flock(held, fcntl.LOCK_UN)
        blocked.join(30 * k.SLOW)
        assert not blocked.is_alive(), 'C: the blocked flock never got the lock after the other mount released'
        fdb = os.open(pc, os.O_RDWR)
        got = take(fdb)
        assert got == 'EAGAIN', f'C: the blocked LOCK_EX was granted after the no-op unlock, a second fd then got the lock: {got}'
        fcntl.flock(fd, fcntl.LOCK_UN)
        assert take(fdb) == 'acquired', 'C: the lock was not released by LOCK_UN of the fd that holds it'
        os.close(fdb)
        os.close(held)
        os.close(fd)
        # D (the BUSY-when-held branch of the explicit unlock): the owner holds LOCK_SH, another mount also holds LOCK_SH, a
        # blocked LOCK_EX of another thread (the upgrade) is in flight: LOCK_UN answers EAGAIN and owes nothing; after the
        # grant a second fd still gets EAGAIN.
        pd = m.path / 'd'
        pd.write_bytes(b'x')
        held2 = os.open(other.path / 'd', os.O_RDWR)
        fcntl.flock(held2, fcntl.LOCK_SH)
        fd = os.open(pd, os.O_RDWR)
        fcntl.flock(fd, fcntl.LOCK_SH)
        before = sum(waiting(i) for i in (1, 2, 3))
        up = threading.Thread(target=fcntl.flock, args=(fd, fcntl.LOCK_EX))
        up.start()
        end = time.monotonic() + 30 * k.SLOW
        while sum(waiting(i) for i in (1, 2, 3)) == before:
            assert time.monotonic() < end, 'D: the upgrade never queued'
            time.sleep(0.005)
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
            raise AssertionError('D: LOCK_UN answered 0 while an upgrade of the held lock is in flight')
        except OSError as e:
            assert e.errno == errno.EAGAIN, f'D: LOCK_UN during an upgrade: {errno.errorcode.get(e.errno, e.errno)}'
        fcntl.flock(held2, fcntl.LOCK_UN)
        up.join(30 * k.SLOW)
        assert not up.is_alive(), 'D: the upgrade was never granted'
        fdb = os.open(pd, os.O_RDWR)
        got = take(fdb)
        assert got == 'EAGAIN', f'D: after the upgrade a second fd got the lock: {got}'
        fcntl.flock(fd, fcntl.LOCK_UN)
        assert take(fdb) == 'acquired', 'D: LOCK_UN of the holder did not free the lock'
        os.close(fdb)
        os.close(held2)
        os.close(fd)
        print('K21: a flock admission refused for a full window waits and goes through (A, B); a same-owner BUSY answers at once (C); an unlock during an upgrade is refused (D) PASS')
    finally:
        c.stop_all()
