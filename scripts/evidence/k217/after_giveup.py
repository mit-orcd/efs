#!/usr/bin/env python3
"""K217: what a program sees after a write() was given up, past what tests/test_k217_dropped_read.py asserts.

The same setup (three members, the writing mount is tests/faults/fullwait-client with EFS_FAULT_GIVE_UP, the hook that
gives a record up as report-stuck does). Prints what each call returns: a second fsync() on the writing descriptor, a
write() of the same range and its fsync(), a second mount's read() and stat(), and the file after a clean unmount and
a fresh mount. Usage: after_giveup.py (needs FUSE, make efsd efs-fuse efs-mgmt tests/faults/fullwait-client).
"""
import errno, os, subprocess, sys, tempfile
from pathlib import Path
root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
import k33_daemons as k  # noqa: E402
from k33_daemons import Cluster, Mount, payload  # noqa: E402

FAULT, plain = root / 'tests/faults/fullwait-client', k.FUSE
BLK, PAGE = 1 << 17, 4096
work = Path(tempfile.mkdtemp(prefix='efs-k217a-', dir=os.environ.get('TMPDIR')))
env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
c = Cluster(work, 'k217a', [1, 2, 3], env)


def call(label, fn, *args, show=None):
    try:
        out = fn(*args)
        print(f'  {label}: {show(out) if show else "ok"}', flush=True)
        return out
    except OSError as e:
        print(f'  {label}: {errno.errorcode[e.errno]}', flush=True)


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
    path = w.path / 'f'
    old, x, y = payload('old', 4 * BLK), payload('x', PAGE), payload('y', PAGE)
    z = payload('z', PAGE)  # the second mount's own bytes
    stored = old[2 * BLK:3 * BLK]

    def what(b):
        head = b[:PAGE]
        name = 'stored' if head == stored[:PAGE] else 'GIVEN-UP x' if head == x else 'y' if head == y else "second mount's z" if head == z else 'other'
        return f'{len(b)} bytes, {name}'

    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
    assert os.pwrite(fd, old, 0) == len(old)
    os.fsync(fd)
    give.write_text('2\n')
    os.pwrite(fd, x, 2 * BLK)
    call('fsync 1', os.fsync, fd)
    assert 'fault-give-up' in w.text(), 'NOTRUN: no record given up'
    call('read, writing descriptor', os.pread, fd, PAGE, 2 * BLK, show=what)
    call('fsync 2, writing descriptor', os.fsync, fd)
    call('write y, same range, writing descriptor', os.pwrite, fd, y, 2 * BLK)
    call('fsync 3', os.fsync, fd)
    call('read, writing descriptor', os.pread, fd, PAGE, 2 * BLK, show=what)
    peer = os.open(other.path / 'f', os.O_RDONLY)
    call('second mount read', os.pread, peer, PAGE, 2 * BLK, show=what)
    call('second mount stat size', os.fstat, peer, show=lambda s: s.st_size)
    os.close(peer)
    call('close, writing descriptor', os.close, fd)
    print(f'  hook lines: {w.text().count("fault-give-up ino=")} (trigger file left: {give.exists()})', flush=True)

    def write_sync(label, p, at, data=y):
        """open(), write(), fsync(), close() on their own, each printed."""
        d = call(f'{label}: open', os.open, p, os.O_RDWR | os.O_CREAT, 0o644)
        if d is None:
            return
        call(f'{label}: write', os.pwrite, d, data, at)
        call(f'{label}: fsync', os.fsync, d)
        call(f'{label}: close', os.close, d)

    write_sync('every descriptor closed, same range', path, 2 * BLK)
    write_sync('a range below the lost chunk', path, 0)
    write_sync('a range above the lost chunk', path, 3 * BLK)
    write_sync('another file on this mount', w.path / 'g', 0)
    write_sync('second mount writes this file', other.path / 'f', 2 * BLK, z)
    write_sync('then this mount, same range', path, 2 * BLK)
    d = os.open(path, os.O_RDONLY)
    call('this mount read', os.pread, d, PAGE, 2 * BLK, show=what)
    call('this mount close of the read-only descriptor', os.close, d)
    d = call('ftruncate to the lost chunk: open', os.open, path, os.O_RDWR)
    call('ftruncate to 2 * 128 KiB', os.ftruncate, d, 2 * BLK)
    call('after it: write', os.pwrite, d, y, 2 * BLK)
    call('after it: fsync', os.fsync, d)
    call('after it: close', os.close, d)
    d = call('ftruncate to 0: open', os.open, path, os.O_RDWR)
    call('ftruncate to 0', os.ftruncate, d, 0)
    call('after 0: write', os.pwrite, d, y, 0)
    call('after 0: fsync', os.fsync, d)
    call('after 0: close', os.close, d)
    r = subprocess.run([k.tool('fusermount3'), '-u', str(w.path)], capture_output=True, text=True, timeout=600)
    w.p.wait(timeout=300)
    print(f'  fusermount3 -u rc={r.returncode} {r.stderr.strip()!r}; efs-fuse exit {w.p.returncode}; '
          f'UNMOUNT DATA LOSS in log: {"UNMOUNT DATA LOSS" in w.text()}')
    fresh = Mount(c, 1, 'fresh')
    fd = os.open(fresh.path / 'f', os.O_RDWR)
    call('fresh mount read', os.pread, fd, PAGE, 2 * BLK, show=what)
    call('fresh mount stat size', os.fstat, fd, show=lambda s: s.st_size)
    call('fresh mount write y + fsync', lambda: (os.pwrite(fd, y, 2 * BLK), os.fsync(fd)))
    call('fresh mount read', os.pread, fd, PAGE, 2 * BLK, show=what)
    os.close(fd)
finally:
    c.stop_all()
