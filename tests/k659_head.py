#!/usr/bin/env python3
"""K659 manual red. Build tests/faults/efsd, efs-mgmt and tests/faults/fullwait-client.
Run python3 tests/k659_head.py over TCP with the assigned EFS_STORE_ROOT.
A stored rewrite heads one lane. A foreground flush needs more places in
that lane before it can report the head. No transport or disk fault.
"""
import errno
import os
from pathlib import Path
import re
import tempfile
import time

import k33_daemons as k

CHUNK, LANES, TICKETS = 128 * 1024, 64, 4096


def check(m):
    path = m.path / 'head'
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        assert os.write(fd, b'a' * CHUNK) == CHUNK
        os.fsync(fd)
        ino = os.fstat(fd).st_ino
        before = len(m.text())
        data = b'b' * CHUNK
        assert os.pwrite(fd, data, 0) == CHUNK
        # This is the actual stored image, not a DMA or admission attempt.
        seen = re.compile(r'dcache ino=(\d+) ci=0 put-record obj=([0-9a-f]+) ')
        end = time.monotonic() + 30
        while time.monotonic() < end:
            head = seen.search(m.text()[before:])
            if head:
                break
            time.sleep(.05)
        else:
            print('NOTRUN K659 rewrite never recorded')
            return 77
        file_id, obj = head[1], int(head[2], 16)
        print(f'K659 initial fsync=0 stat_ino={ino} file={file_id} rewrite ci=0 object={obj}')
        # Every 64th chunk belongs to the very same lane of this inode.
        for j in range(1, TICKETS + 1):
            n = os.pwrite(fd, data, j * LANES * CHUNK)
            assert n == CHUNK, (j, n)
        print(f'K659 wrote {TICKETS + 1} full chunks on lane zero')
        start = time.monotonic()
        error = 0
        try:
            os.fsync(fd)
        except OSError as exc:
            error = exc.errno
        log = m.text()[before:]
        full = re.search(r'put-stream-full shard=\d+ live=(\d+) head_ino=' + file_id +
                         rf' head_ci=0 head_object={obj} ino={file_id} ci=\d+ rc=-?\d+', log)
        print(f'K659 fsync errno={error} seconds={time.monotonic()-start:.3f}',
              full[0] if full else 'no matching blocked stream')
        if not error:
            assert os.pread(fd, CHUNK, 0) == data
            print('K659 not shown, fsync succeeded')
            return 0
        if error != errno.EIO or not full or int(full[1]) < TICKETS:
            print('NOTRUN K659 error without the required head evidence')
            return 77
        print('FAIL K659 fsync returned EIO behind its own stored rewrite')
        return 1
    finally:
        try:
            os.close(fd)
        except OSError as exc:
            print(f'K659 cleanup close errno={exc.errno}')


def main():
    k.FUSE = k.root / 'tests/faults/fullwait-client'
    if not k.fuse_ok() or b'EFS_FAULT_BG_REPORT_HOLD' not in k.FUSE.read_bytes():
        print('NOTRUN K659 needs FUSE and the background REPORT hold')
        return 77
    work = Path(tempfile.mkdtemp(prefix='head-', dir=os.environ['TMPDIR']))
    c = k.Cluster(work, 'k659', (1, 2, 3), dict(os.environ))
    try:
        c.start(1)
        c.start(2, join=1)
        c.start(3, join=1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        m = k.Mount(c, 1, 'writer', env=dict(c.env, EFS_DCACHE_TRACE='1',
                                            EFS_FAULT_BG_REPORT_HOLD='1'))
        print(work, m.path)
        return check(m)
    finally:
        c.stop_all()


if __name__ == '__main__':
    raise SystemExit(main())
