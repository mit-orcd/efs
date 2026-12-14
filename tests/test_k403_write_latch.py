#!/usr/bin/env python3
"""K403: after one fsync() answered EIO for given-up bytes, the file is usable again on that mount.

Three private members; the writing mount is tests/faults/fullwait-client with EFS_FAULT_GIVE_UP, which gives one record
up as report-stuck does, once per file written (the hook removes its trigger file). The given-up range lies below the
published size. Per cell, on a file of its own with its own give-up: the first fsync() is EIO, a retried fsync()
returns 0, read() returns the stored bytes, and then: reopen after closing every descriptor; write another range; write
after a second mount wrote the file; ftruncate(); ftruncate() to 0. Not covered: a give-up past the published size
(K201's cut, tests/test_k201_mounted.py), report-stuck and report-span-lost themselves.
Usage: test_k403_write_latch.py [past] (past prints three cells with the lost byte past the published size; needs FUSE, make efsd efs-fuse efs-mgmt tests/faults/efsd tests/faults/fullwait-client).
"""
import errno, os, sys, tempfile
from pathlib import Path
import k33_daemons as k
from k33_daemons import Cluster, Mount, payload

FAULT, plain = Path(__file__).resolve().parent / 'faults/fullwait-client', k.FUSE
BLK, PAGE = 1 << 17, 4096
work = Path(tempfile.mkdtemp(prefix='efs-k403-', dir=os.environ.get('TMPDIR')))
env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
c = Cluster(work, 'k403', [1, 2, 3], env)
failed = []
PAST = sys.argv[1:] == ['past']  # print only: give-ups past the published size (K201's side)


def check(cell, what, fn, *args, want=None):
    try:
        out = fn(*args)
    except OSError as e:
        out = errno.errorcode[e.errno]
    if want is not None and out != want:
        failed.append(f'{cell}: {what}: {str(out)[:40]!r}')




def show(cell, what, fn, *args):
    try:
        out = fn(*args)
    except OSError as e:
        out = errno.errorcode[e.errno]
    print(f'  {cell}: {what}: {out}', flush=True)
    return out


try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_members([1, 2, 3], 3)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    other = Mount(c, 2, 'other')
    give = work / 'giveup'
    k.FUSE = FAULT
    w = Mount(c, 1, 'writer', env=dict(env, EFS_FAULT_GIVE_UP=str(give)))
    k.FUSE = plain
    old, x, y, z = payload('old', 4 * BLK), payload('x', PAGE), payload('y', PAGE), payload('z', PAGE)
    stored = old[2 * BLK:2 * BLK + PAGE]
    cells = () if PAST else ('reopen', 'range', 'other-mount', 'truncate', 'truncate-0')
    for n, cell in enumerate(cells):
        path = w.path / cell
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
        assert os.pwrite(fd, old, 0) == len(old)
        os.fsync(fd)
        give.write_text('2\n')
        os.pwrite(fd, x, 2 * BLK)
        check(cell, 'first fsync', os.fsync, fd, want='EIO')
        assert w.text().count('fault-give-up ino=') == n + 1, 'NOTRUN: no record given up'
        check(cell, 'retried fsync', lambda: os.fsync(fd) or 0, want=0)
        check(cell, 'read', os.pread, fd, PAGE, 2 * BLK, want=stored)
        at = 2 * BLK
        if cell == 'reopen':
            check(cell, 'close before reopen', lambda: os.close(fd) or 0, want=0)
            fd = os.open(path, os.O_RDWR)
        elif cell == 'range':
            at = 0
        elif cell == 'other-mount':
            peer = os.open(other.path / cell, os.O_RDWR)
            check(cell, 'second mount write', os.pwrite, peer, z, at, want=PAGE)
            check(cell, 'second mount close', lambda: os.close(peer) or 0, want=0)
            check(cell, 'read of its bytes', os.pread, fd, PAGE, at, want=z)
        else:
            size = at if cell == 'truncate' else 0
            check(cell, 'ftruncate', lambda: os.ftruncate(fd, size) or 0, want=0)
            at = size
        check(cell, 'write', os.pwrite, fd, y, at, want=PAGE)
        check(cell, 'fsync', lambda: os.fsync(fd) or 0, want=0)
        check(cell, 'read back', os.pread, fd, PAGE, at, want=y)
        check(cell, 'close', lambda: os.close(fd) or 0, want=0)
        peer = os.open(other.path / cell, os.O_RDONLY)
        check(cell, 'second mount reads it', os.pread, peer, PAGE, at, want=y)
        os.close(peer)
    for n, (cell, flags, gap) in enumerate((('at-size', 0, 0), ('append', os.O_APPEND, 0), ('gap', 0, BLK))
                                           if PAST else ()):
        path = w.path / cell
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
        assert os.pwrite(fd, old[:2 * BLK], 0) == 2 * BLK
        os.fsync(fd)
        give.write_text('2\n')
        os.pwrite(fd, x, 2 * BLK)  # past the published size
        show(cell, 'first fsync', lambda: os.fsync(fd) or 0)
        assert w.text().count('fault-give-up ino=') == n + 1, 'NOTRUN: no record given up'
        size = show(cell, 'stat size', lambda: os.stat(path).st_size)
        if flags:
            show(cell, 'close before reopen', lambda: os.close(fd) or 'ok')
            fd = show(cell, 'open O_APPEND', os.open, path, os.O_RDWR | flags)
        at = (size if isinstance(size, int) else 2 * BLK) + gap
        show(cell, f'write at {at}', os.pwrite, fd, y, at)
        show(cell, 'fsync', lambda: os.fsync(fd) or 0)
        show(cell, 'stat size after', lambda: os.stat(path).st_size)
        show(cell, 'close', lambda: os.close(fd) or 0)
finally:
    c.stop_all()
if PAST:
    raise SystemExit(0)
assert not failed, 'K403:\n  ' + '\n  '.join(failed)
print('K403 write latch: after one EIO the retried fsync() returns 0, the stored bytes are read and the file takes '
      'writes after reopen, at another range, after the other mount wrote it and after ftruncate() (5 cells) PASS')
