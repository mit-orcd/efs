#!/usr/bin/env python3
"""K187 gate: a read() on a descriptor held open sees what another client appended, without fstat() or a new open.

Three members on loopback (tests/k33_daemons.py), mounts A (node 1) and B (node 2). B opens a file, reads it to its
end and keeps the descriptor; A appends, fsync()s and closes. B then only read()s that descriptor (raw
os.read/os.pread: Python's file objects call fstat), at the old end, across it, in sequence, and, in the last case,
while it holds an unflushed write of its own on the file. The first read after A's close() must return the appended
bytes. B is tests/faults/mapttl-client with a freshness of 0 ms, so the 200 ms the product lets a size stand before it
asks again is not waited for (tests/test_k185_read.py covers that stamp). Before the fix the reads stay at the old end.

Skipped (NOTRUN, exit 0) without /dev/fuse, fusermount3 or efs-fuse.
"""
import hashlib, os, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount, EFSD, MGMT, fuse_ok  # noqa: E402

TTL_CLIENT = Path(__file__).resolve().parents[1] / 'tests/faults/mapttl-client'
for binary in (EFSD, MGMT, TTL_CLIENT):
    if not binary.exists():
        sys.exit(f'{binary} missing: build it with make')
if not fuse_ok():
    print('K187 held read after a grow: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
    sys.exit(0)

M = 1 << 20
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'


def content(seed, n):
    """n bytes, none zero, so a zero in a read is never file content."""
    return hashlib.shake_256(seed.encode()).digest(n).translate(bytes([1] + list(range(1, 256))))


def make(A, B, name, old):
    """A writes the file, B opens it and reads it to the end. Returns B's descriptor."""
    with open(A.path / name, 'wb') as f:
        f.write(old)
    fd = os.open(B.path / name, os.O_RDONLY if name != 'dirty' else os.O_RDWR)
    assert os.pread(fd, len(old) + 4096, 0) == old, f'SETUP {name}: B read of the old file'
    assert os.pread(fd, 4096, len(old)) == b'', f'SETUP {name}: B read at the old end'
    return fd


def append(A, name, more):
    w = os.open(A.path / name, os.O_WRONLY | os.O_APPEND)
    assert os.write(w, more) == len(more), f'SETUP {name}: A append'
    os.fsync(w)
    os.close(w)


def reads(name, got, want):
    assert got == want, f'{name}: read returned {len(got)} bytes, want {len(want)} (held descriptor, no fstat)'
    print(f'{name}: {len(want)} bytes', flush=True)


def run(A, B):
    # at the old end, below one chunk and past one: the shapes of the row's reproducer, and an empty file
    for name, old_n, new_n in (('small', 100000, 200000), ('chunks', 198604, 397208), ('empty', 0, 300000)):
        old, more = content(name + 'old', old_n), content(name + 'more', new_n - old_n)
        fd = make(A, B, name, old)
        append(A, name, more)
        reads(name, os.pread(fd, M, old_n), more)
        assert os.pread(fd, M, 0) == old + more, f'{name}: whole file'
        os.close(fd)
    # across the old end
    old, more = content('across-old', 300000), content('across-more', 700000)
    fd = make(A, B, 'across', old)
    append(A, 'across', more)
    reads('across', os.pread(fd, M, 262144), (old + more)[262144:262144 + M])
    os.close(fd)
    # a follower: sequential read() to the end, twice more after two appends
    old = content('follow', 100000)
    fd = make(A, B, 'follow', old)
    os.lseek(fd, len(old), os.SEEK_SET)
    for n in range(2):
        more = content(f'follow{n}', 50000 + n)
        append(A, 'follow', more)
        reads(f'follow {n}', os.read(fd, M), more)
    os.close(fd)
    # the reader holds an unflushed write of its own inside the file
    old, more, mine = content('dirty-old', 300000), content('dirty-more', 300000), content('dirty-mine', 4096)
    fd = make(A, B, 'dirty', old)
    assert os.pwrite(fd, mine, 0) == len(mine), 'SETUP dirty: B write'
    append(A, 'dirty', more)
    reads('dirty', os.pread(fd, M, len(old)), more)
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
    k33_daemons.FUSE, normal = TTL_CLIENT, k33_daemons.FUSE
    try:
        B = Mount(c, 2, 'b', env=dict(env, EFS_FAULT_MAP_TTL_MS='0'))
    finally:
        k33_daemons.FUSE = normal
    run(A, B)
    B.close()
    A.close()
finally:
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
print('K187 held read after a grow: PASS')
