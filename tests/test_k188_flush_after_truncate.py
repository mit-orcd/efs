#!/usr/bin/env python3
"""K188 gate: one client's late flush does not put back a length another client truncated away.

Three members on loopback (tests/k33_daemons.py), mounts A (node 1) and B (node 2). B holds a 1 MiB file open and
writes 4 KiB at offset 0 without fsync; A truncates the file to 0, writes 100 KiB and closes; B fsyncs and closes and
unmounts. A fresh mount C (node 3) must then see 100 KiB. A local file system leaves exactly that, and so does NFS here
(B's write ends inside A's 100 KiB). Every other file was truncated and written again before B opens it: a client
sends such a file's content epoch with its flush, and a never-truncated file's flush carries none. Bytes 4 KiB to 100 KiB are A's. The first 4 KiB are A's (local file system: the
truncate cuts B's earlier write) or B's (NFS: B's late flush lands over them); the run prints which.

Skipped (NOTRUN, exit 0) without /dev/fuse, fusermount3 or efs-fuse. EFS_K188_ROUNDS=4 files, one after the other.
"""
import hashlib, os, shutil, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, Mount, EFSD, MGMT, fuse_ok, mgmt  # noqa: E402

for binary in (EFSD, MGMT):
    if not binary.exists():
        sys.exit(f'{binary} missing: build it with make')
if not fuse_ok():
    print('K188 flush after truncate: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
    sys.exit(0)

K = 1024
OLD, NEW, MINE = 1024 * K, 100 * K, 4 * K
ROUNDS = int(os.environ.get('EFS_K188_ROUNDS') or 4)
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'


def content(seed, n):
    """n bytes, none zero, so a zero in a read is never file content."""
    return hashlib.shake_256(seed.encode()).digest(n).translate(bytes([1] + list(range(1, 256))))


def member_size(ino):
    for i in (1, 2, 3):
        _, out = mgmt(env, 'raft-getattr', c.ep(i), str(ino))
        if 'status=0 ' in out:
            return int(out.split(' size=')[1].split()[0])
    return None


def awaited(ino, size):
    end = time.monotonic() + 30
    while (got := member_size(ino)) != size:
        assert time.monotonic() < end, f'SETUP ino {ino}: member size {got}, want {size}'
        time.sleep(0.02)


def one(A, B, name, truncated_before):
    old, new, mine = content(name + 'old', OLD), content(name + 'new', NEW), content(name + 'mine', MINE)
    for data in ((b'x', old) if truncated_before else (old,)):  # the second open truncates
        with open(A.path / name, 'wb') as f:
            f.write(data)
    ino = os.stat(A.path / name).st_ino
    awaited(ino, OLD)
    fd = os.open(B.path / name, os.O_RDWR)
    assert os.pread(fd, OLD, 0) == old, f'SETUP {name}: B read'
    w = os.open(A.path / name, os.O_WRONLY)
    assert os.pwrite(fd, mine, 0) == MINE, f'SETUP {name}: B write'
    os.ftruncate(w, 0)  # nothing between B's write and this: B must not have flushed yet
    assert os.pwrite(w, new, 0) == NEW, f'SETUP {name}: A write'
    os.close(w)
    closed = member_size(ino)
    os.fsync(fd)
    os.close(fd)
    print(f'{name}: truncated_before={truncated_before} member size after A close={closed} '
          f'after B fsync={member_size(ino)}', flush=True)
    return ino, new, mine


work = Path(tempfile.mkdtemp(prefix='efs-k188-', dir=os.environ.get('TMPDIR')))
c = Cluster(work, 'k188', [1, 2, 3], env)
bad = []
try:
    c.start(1)
    for i in (2, 3):
        c.start(i, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    A = Mount(c, 1, 'a')
    B = Mount(c, 2, 'b')
    files = {f'f{n}': one(A, B, f'f{n}', n % 2 == 1) for n in range(ROUNDS)}
    B.close()  # nothing of B's is left to publish
    C = Mount(c, 3, 'c')
    for name, (ino, new, mine) in files.items():
        size = os.stat(C.path / name).st_size
        with open(C.path / name, 'rb') as f:
            data = f.read()
        head = 'A' if data[:MINE] == new[:MINE] else 'B' if data[:MINE] == mine else 'neither'
        body = data[MINE:NEW] == new[MINE:]
        tail = data[NEW:]
        line = (f'{name}: C size={size} read={len(data)} member={member_size(ino)} first4k={head} 4k-100k_is_A={body} '
                f'past_100k={len(tail)} zeros_there={tail.count(0)}')
        print(line, flush=True)
        if not (size == len(data) == NEW and body and head != 'neither'):
            bad.append(line)
    C.close()
    A.close()
finally:
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
assert not bad, f'K188 FAIL in {len(bad)} of {ROUNDS} files, want size {NEW}:\n' + '\n'.join(bad)
print(f'K188 flush after truncate: PASS ({ROUNDS} files)')
