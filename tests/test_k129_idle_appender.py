#!/usr/bin/env python3
"""K129: a client that stops appending must not hold back another client's appends.

Mount A opens a file O_APPEND, appends 50 records of 4 KiB and then idles with the
descriptor open and no fsync. Mount B then appends 20 records to the same file.
Before the fix A's unpublished bytes kept their OPEN reservation rows, the server
refused every reserve from B (BUSY) and B's first write failed with EIO after the
~26 s reserve loop (docs/status/2026-11/k129-idle-appender-20261112.md). The fix
publishes an idle owner's bytes from the lease retry worker once they are one
second old, so every B call returns 0 within
  BOUND_S = 1.0 s  unpublished-ownership age (efs_open_append_burst_note)
          + 0.1 s  retry worker period
          + 1.0 s  the pass deadline that bounds the publication
          + 0.064 s one reserve retry pause (BUSY backoff cap)
and A's final close and the file's content are checked: 70 records, none lost.
Three loopback daemons (tests/k33_daemons.py), two efs-fuse mounts, about 30 s;
make test-long. The reproducer with the other variants (A closed, A killed, a
waiting B) is scripts/evidence/task-gh/idle_appender.py.
"""
import os, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, Mount, fuse_ok  # noqa: E402

REC, A_RECORDS, B_RECORDS = 4096, 50, 20
BOUND_S = 1.0 + 0.1 + 1.0 + 0.064


def body(who, i):
    return (f'{who}{i:06d}'.encode() * 600)[:REC]


def main():
    if not fuse_ok():
        print('k129 idle appender: SKIP (no /dev/fuse, fusermount3 or efs-fuse)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k129-', dir=os.environ.get('TMPDIR')))
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = Cluster(work, 'c', [1, 2, 3], env)
    mounts = []
    try:
        c.start(1); c.start(2, join=1); c.start(3, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        c.wait_members([1, 2, 3], 3)
        a, b = Mount(c, 1, 'A'), Mount(c, 1, 'B')
        mounts += [a, b]
        fda = os.open(a.path / 'f', os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        for i in range(A_RECORDS):
            os.write(fda, body('A', i))
        fdb = os.open(b.path / 'f', os.O_WRONLY | os.O_APPEND)
        worst = 0.0
        for i in range(B_RECORDS):
            t = time.time()
            os.write(fdb, body('B', i))  # an OSError here is the K129 failure
            worst = max(worst, time.time() - t)
            assert worst <= BOUND_S, f'B record {i} took {worst:.2f} s, bound {BOUND_S:.2f} s'
        os.close(fdb)
        os.close(fda)
        size = (a.path / 'f').stat().st_size
        assert size == (A_RECORDS + B_RECORDS) * REC, f'size {size}'
        print(f'k129 idle appender: PASS (B {B_RECORDS} records, slowest call {worst:.2f} s, bound {BOUND_S:.2f} s)')
        return 0
    finally:
        for m in mounts:
            m.close()
        c.stop_all()
        import shutil
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main())
