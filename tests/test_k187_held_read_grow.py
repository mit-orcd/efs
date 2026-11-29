#!/usr/bin/env python3
"""K187 gate: a read() on a descriptor held open sees what another client appended, without fstat() or a new open.

Three members on loopback (tests/k33_daemons.py), mounts A (node 1) and B (node 2). B opens a file, reads it to its
end and keeps the descriptor; A appends and closes, and the test waits until the members have the new size. B then
only read()s that descriptor (raw os.read/os.pread: Python's file objects call fstat), at the old end, across it, in
a sequential loop, and, in the last case, while it holds an unflushed write of its own on the file. Each case must
show the appended bytes within BOUND seconds (the client asks again once its size is older than 200 ms); every
answer before that must be the old end of the file. Before the fix the answers stay the old end for ever.

Skipped (NOTRUN, exit 0) without /dev/fuse, fusermount3 or efs-fuse.
"""
import hashlib, os, shutil, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, Mount, EFSD, MGMT, fuse_ok, mgmt  # noqa: E402

for binary in (EFSD, MGMT):
    if not binary.exists():
        sys.exit(f'{binary} missing: build it with make')
if not fuse_ok():
    print('K187 held read after a grow: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
    sys.exit(0)

BOUND = 5.0
M = 1 << 20
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'


def content(seed, n):
    """n bytes, none zero, so a zero in a read is never file content."""
    return hashlib.shake_256(seed.encode()).digest(n).translate(bytes([1] + list(range(1, 256))))


def awaited(ino, size):
    end = time.monotonic() + 30
    while True:
        got = None
        for i in (1, 2, 3):
            _, out = mgmt(env, 'raft-getattr', c.ep(i), str(ino))
            if 'status=0 ' in out:
                got = int(out.split(' size=')[1].split()[0])
                break
        if got == size:
            return
        assert time.monotonic() < end, f'SETUP ino {ino}: member size {got}, want {size}'
        time.sleep(0.02)


def make(A, B, name, old):
    """A writes the file, B opens it and reads it to the end. Returns B's descriptor and the inode."""
    with open(A.path / name, 'wb') as f:
        f.write(old)
    ino = os.stat(A.path / name).st_ino
    awaited(ino, len(old))
    fd = os.open(B.path / name, os.O_RDONLY if name != 'dirty' else os.O_RDWR)
    assert os.pread(fd, len(old) + 4096, 0) == old, f'SETUP {name}: B read of the old file'
    assert os.pread(fd, 4096, len(old)) == b'', f'SETUP {name}: B read at the old end'
    return fd, ino


def append(A, name, ino, old, more):
    w = os.open(A.path / name, os.O_WRONLY | os.O_APPEND)
    assert os.write(w, more) == len(more), f'SETUP {name}: A append'
    os.close(w)
    awaited(ino, len(old) + len(more))


def reaches(name, read, before, after):
    """Repeat read() until it returns after; every earlier answer is before."""
    start = time.monotonic()
    while (got := read()) != after:
        assert got == before, f'{name}: read returned {len(got)} bytes that are neither the old end nor the new'
        assert time.monotonic() - start < BOUND, \
            f'{name}: after {BOUND} s still {len(got)} bytes, want {len(after)} (held descriptor, no fstat)'
        time.sleep(0.02)
    print(f'{name}: {len(after)} bytes after {time.monotonic() - start:.2f} s', flush=True)


def run(A, B):
    # at the old end, below one chunk and past one: the shapes of the row's reproducer, and an empty file
    for name, old_n, new_n in (('small', 100000, 200000), ('chunks', 198604, 397208), ('empty', 0, 300000)):
        old, more = content(name + 'old', old_n), content(name + 'more', new_n - old_n)
        fd, ino = make(A, B, name, old)
        append(A, name, ino, old, more)
        reaches(name, lambda: os.pread(fd, M, old_n), b'', more)
        assert os.pread(fd, M, 0) == old + more, f'{name}: whole file'
        os.close(fd)
    # across the old end: the answer before is the short read the old size gives
    old, more = content('across-old', 300000), content('across-more', 700000)
    fd, ino = make(A, B, 'across', old)
    append(A, 'across', ino, old, more)
    reaches('across', lambda: os.pread(fd, M, 262144), old[262144:], (old + more)[262144:262144 + M])
    os.close(fd)
    # a follower: sequential read() to the end, twice more after two appends
    old = content('follow', 100000)
    fd, ino = make(A, B, 'follow', old)
    os.lseek(fd, len(old), os.SEEK_SET)
    for n in range(2):
        more = content(f'follow{n}', 50000 + n)
        append(A, 'follow', ino, old, more)
        reaches(f'follow {n}', lambda: os.read(fd, M), b'', more)
        old += more
    os.close(fd)
    # the reader holds an unflushed write of its own inside the file
    old, more, mine = content('dirty-old', 300000), content('dirty-more', 300000), content('dirty-mine', 4096)
    fd, ino = make(A, B, 'dirty', old)
    assert os.pwrite(fd, mine, 0) == len(mine), 'SETUP dirty: B write'
    append(A, 'dirty', ino, old, more)
    reaches('dirty', lambda: os.pread(fd, M, len(old)), b'', more)
    assert os.pread(fd, M, 0) == mine + (old + more)[len(mine):], 'dirty: own bytes and the appended ones'
    os.fsync(fd)
    os.close(fd)


work = Path(tempfile.mkdtemp(prefix='efs-k187-', dir=os.environ.get('TMPDIR')))
c = Cluster(work, 'k187', [1, 2, 3], env)
try:
    c.start(1)
    for i in (2, 3):
        c.start(i, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    A = Mount(c, 1, 'a')
    B = Mount(c, 2, 'b')
    run(A, B)
    B.close()
    A.close()
finally:
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
print('K187 held read after a grow: PASS')
