#!/usr/bin/env python3
"""K338: a pwrite() past an open append reservation must not return before its bytes can be read.

Two mounts hold one file open. A management client reserves an append range and never publishes it, so the row stays
OPEN. B then pwrite()s a block past the reserved end whose metadata is in the OTHER Raft group than the inode's (an
odd-numbered block) and fsync()s. Either the call waits for the reservation, or pread() on the same descriptor returns
the bytes at once; before the fix it returned 0 and pread() returned nothing. The reservation is then fenced, and the
waiting write, or its repeat after EIO, must succeed and read back.
"""
import errno, os, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from pathlib import Path
from uuid import uuid4
sys.path.insert(0, str(Path(__file__).resolve().parent))
from sanitize_env import timeout  # noqa: E402
from k33_daemons import Cluster, Mount, MGMT, cached, fuse_ok  # noqa: E402

CS = 128 * 1024
# A write that does not wait for the reservation returns in tens of ms.
RETURNS_S = 5


def main():
    if not fuse_ok():
        print('k338 hidden write: SKIP (no /dev/fuse, fusermount3 or efs-fuse)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k338-', dir=os.environ.get('TMPDIR')))
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = Cluster(work, 'c', [1, 2, 3], env)
    try:
        c.start(1); c.start(2, join=1); c.start(3, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        c.wait_members([1, 2, 3], 3)
        a, b = Mount(c, 1, 'A'), Mount(c, 2, 'B')
        fda = cached(os.open(a.path / 'f', os.O_WRONLY | os.O_CREAT, 0o644))
        fdb = cached(os.open(b.path / 'f', os.O_RDWR))
        assert os.pwrite(fda, b'a' * CS, 0) == CS
        os.fsync(fda)
        ino = os.fstat(fdb).st_ino
        holder = uuid4().hex
        q = subprocess.run([str(MGMT), 'raft-append', c.ep(1), str(ino), '4096'],
                           env=dict(env, EFS_MGMT_SESSION=holder), check=True, capture_output=True, text=True,
                           timeout=120)
        assert 'status=0 ' in q.stdout and f'size={CS + 4096}' in q.stdout, q.stdout
        mine = b'b' * CS

        def write():
            assert os.pwrite(fdb, mine, 3 * CS) == CS
            os.fsync(fdb)
            return os.pread(fdb, CS, 3 * CS)

        def fence():
            subprocess.run([str(MGMT), 'raft-session', c.ep(1), 'fence', holder], check=True, env=env,
                           capture_output=True, timeout=120)

        with ThreadPoolExecutor(1) as pool:
            job = pool.submit(write)
            try:
                got = job.result(timeout=RETURNS_S)
                waited = False
            except TimeoutError:
                waited = True
                fence()
                try:
                    got = job.result(timeout=timeout(60))
                except OSError as e:
                    # the fence completes only once the waiting write has given up, as for a block in the inode's own
                    # group; the same write must then succeed
                    assert e.errno == errno.EIO, e
                    got = write()
        when = 'after the fence' if waited else 'beside an open reservation'
        assert got == mine, f'pwrite() and fsync() returned 0 {when}; pread() on the same descriptor gave {len(got)} bytes'
        if not waited:
            fence()
        os.close(fdb)
        os.close(fda)
        how = 'the write waited for the reservation' if waited else 'readable at once'
        print(f'k338 hidden write: PASS ({how})')
        return 0
    finally:
        c.stop_all()
        import shutil
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main())
