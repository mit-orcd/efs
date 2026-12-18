#!/usr/bin/env python3
"""K338: a pwrite() past another mount's open append reservation must not return before its bytes can be read.

Mount A (a faults client) appends 4096 bytes to a file and stops, SIGSTOP, with its reservation OPEN and unpublished
(EFS_FAULT_APPEND_RESERVED_STOP); mount B has the file open too. B pwrite()s 128 KiB at block 3, which is past the
reserved end and whose metadata is in the OTHER Raft group than the inode's (an odd block), and fsync()s.
Either the call waits for the reservation, or the bytes are readable at once. Before the fix both calls returned 0 and
a third mount read nothing at that offset. A is resumed after PAUSE_S seconds (argument, default 3; 10 for the wait
cell): the write then returns 131072, and the third mount reads B's bytes and A's record.
Three loopback daemons, three mounts, about 20 s. By hand and in the sanitizer entries (no room left in the gate).
"""
import os, signal, sys, tempfile
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from pathlib import Path
root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'tests'))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount, fuse_ok  # noqa: E402

CS = 128 * 1024
REC = 4096


def main(pause_s):
    if not fuse_ok():
        print('k338 hidden write: SKIP (no /dev/fuse, fusermount3 or efs-fuse)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k338-', dir=os.environ.get('TMPDIR')))
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = Cluster(work, 'c', [1, 2, 3], env)
    A = None
    fa = fb = None
    owner = job = None
    pool = ThreadPoolExecutor(2)
    try:
        c.start(1); c.start(2, join=1); c.start(3, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        c.wait_members([1, 2, 3], 3)
        marker = work / 'stop-after-reserve'
        binary = k33_daemons.FUSE
        try:
            k33_daemons.FUSE = root / 'tests/faults/fullwait-client'
            A = Mount(c, 2, 'A', env=dict(env, EFS_FAULT_APPEND_RESERVED_STOP=str(marker)))
        finally:
            k33_daemons.FUSE = binary
        B, C = Mount(c, 1, 'B'), Mount(c, 3, 'C')
        fa = os.open(A.path / 'f', os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        fb = os.open(B.path / 'f', os.O_RDWR)
        assert os.write(fa, b'z' * CS) == CS
        os.fsync(fa)
        marker.touch()
        owner = pool.submit(os.write, fa, b'a' * REC)
        A.wait_log(r'append-reserved-stop ino=')
        mine = b'b' * CS

        def write():
            n = os.pwrite(fb, mine, 3 * CS)
            os.fsync(fb)
            return n

        def third():
            fd = os.open(C.path / 'f', os.O_RDONLY)
            try:
                return os.pread(fd, CS, 3 * CS)
            finally:
                os.close(fd)

        job = pool.submit(write)
        try:
            assert job.result(timeout=pause_s) == CS
            got = third()
            assert got == mine, (f'pwrite() and fsync() returned 0 beside an open reservation; a third mount reads '
                                 f'{len(got)} bytes there')
            how = 'readable at once'
        except TimeoutError:
            os.kill(A.p.pid, signal.SIGCONT)
            n = job.result(timeout=60)  # an EIO here: the paused appender turned a slow peer into an error
            assert n == CS, n
            assert owner.result(timeout=60) == REC
            got = third()
            assert got == mine, f'the write returned {n}; a third mount reads {len(got)} bytes there'
            how = f'the write waited {pause_s} s and then returned {n}'
        assert (C.path / 'f').read_bytes()[CS:CS + REC] == b'a' * REC
        print(f'k338 hidden write: PASS ({how})')
        return 0
    finally:
        if A is not None and A.p.poll() is None:
            os.kill(A.p.pid, signal.SIGCONT)
        # The test's own descriptors keep the mounts busy: wait for the calls that use them, then close them
        # before the stop unmounts (Mount.close() fails on a mount this process still holds).
        for fut in (owner, job):
            if fut is not None:
                try:
                    fut.result(timeout=60)
                except Exception:
                    pass
        for fd in (fa, fb):
            if fd is not None:
                os.close(fd)
        pool.shutdown(wait=False)
        c.stop_all()
        import shutil
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main(float(sys.argv[1]) if len(sys.argv) > 1 else 3.0))
