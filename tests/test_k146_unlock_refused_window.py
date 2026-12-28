#!/usr/bin/env python3
"""K146 cell (lead spec, Codex review): the last close() while the server UNLOCK fails leaves the lock held for another mount
only until the window ends, and then B gets it.

Three loopback daemons (tests/k33_daemons.py, EFS_FAULT efsd) with EFS_FAULT_FLOCK_UN_FAIL_FILE (src/server/handler.c:140-149:
the first unlock request that finds the file refuses it, answered with an error, not executed). Mount A takes flock(LOCK_EX), closes
its last fd while the next unlock is refused, and close() is asserted to return normally. Mount B (flock-client, same file) tries
flock(LOCK_EX|LOCK_NB) in a loop: EWOULDBLOCK until the release happens, then the lock is taken. The time from close() to B's
acquisition is recorded and must be within 30 s (K146 row: "FUSE INTERRUPT does not cut the window wait (at most 30 s)").

POSIX terms: close(fd) returns 0 when the fd is released; flock(2) says the lock is released when the last fd for the open file
description is closed, so B's LOCK_EX|LOCK_NB fails with EWOULDBLOCK (EAGAIN) until then, and must succeed after. A FUSE release
result is not returned to close(2) by Linux, so the cell asserts close returns normally and that the refusal happened (the daemon
logs it). Exit 0: the lock reached B within the bound. 1: B never got it, or got it after the bound. 3 (NOTRUN): no FUSE or the
flock client is not built. The raw timing is printed as `K146 cell: B acquired after X s`.
Guard, not a red: on the Dec 17 runs (nuc, 3 solo and 8 copies) B took the lock within 0.00-0.05 s in 1-2 tries, so this cell did
NOT reach the 30 s window wait the row describes (the drain on B's first acquire released it). The 30 s is only the upper bound."""
import errno, fcntl, os, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

BOUND = 30.0


def main():
    with tempfile.TemporaryDirectory(prefix='efs-k146c-', dir=os.environ.get('TMPDIR')) as w:
        work = Path(w)
        if not k.fuse_ok():
            print('NOTRUN: FUSE device or fusermount3 unavailable: not a pass'); return 3
        gate = work / 'un-fail'
        env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
        env['EFS_TRANSPORT'] = k.run_transport(env)
        k.EFSD = k.root / 'tests/faults/efsd'
        k.FUSE = k.root / 'tests/faults/flock-client'
        if not k.FUSE.exists():
            print('NOTRUN: needs tests/faults/flock-client (make tests/faults/flock-client): not a pass'); return 3
        c = k.Cluster(work, 'c', (1, 2, 3), dict(env, EFS_FAULT_FLOCK_UN_FAIL_FILE=str(gate)))

        def refusals():
            return sum(c.log(i).count('refused an unlock') for i in (1, 2, 3))

        try:
            for i in (1, 2, 3):
                c.start(i, join=None if i == 1 else 1)
            c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
            k.place_leaders(c, 3, groups=(0, 2), timeout=30)
            a, b = k.Mount(c, 1, 'a'), k.Mount(c, 2, 'b')
            path = a.path / 'f'
            path.write_bytes(b'x')
            fdb = os.open(b.path / 'f', os.O_RDWR)
            fda = os.open(path, os.O_RDWR)
            fcntl.flock(fda, fcntl.LOCK_EX)
            before = refusals()
            gate.write_text('')                  # the next unlock request is refused once
            os.close(fda)                        # the last fd of A: close() must return normally
            end = time.monotonic() + 30 * k.SLOW
            while refusals() == before:
                assert time.monotonic() < end, 'no daemon refused an unlock: the failure was not armed'
                time.sleep(0.005)
            t0 = time.monotonic()
            took, tries, first = None, 0, None
            while True:
                tries += 1
                try:
                    fcntl.flock(fdb, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    took = time.monotonic() - t0
                    break
                except OSError as e:
                    assert e.errno in (errno.EWOULDBLOCK, errno.EAGAIN), f'flock on B: errno {e.errno}, not EWOULDBLOCK'
                    first = first or errno.errorcode[e.errno]
                if time.monotonic() - t0 > BOUND * k.SLOW:
                    raise AssertionError(f'B still refused after {BOUND * k.SLOW:.0f} s: the lock outlived the window')
                time.sleep(0.05)
            print(f'K146 cell: B acquired after {took:.2f} s in {tries} try(s); first try: {first or "acquired"} '
                  f'(bound {BOUND * k.SLOW:.0f} s)', flush=True)
            assert took <= BOUND * k.SLOW
            os.close(fdb)
            a.close(); b.close()
            print('K146 unlock refused at close: lock released within the window PASS', flush=True)
            return 0
        finally:
            c.stop_all()


if __name__ == '__main__':
    sys.exit(main())
