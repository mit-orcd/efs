#!/usr/bin/env python3
"""K188 gate: one client's late flush does not put back a length another client truncated away.

Three members on loopback (tests/k33_daemons.py), mounts A (node 1) and B (node 2). B holds a 1 MiB file open,
writes 4 KiB without fsync at offset 0 or 500 KiB and is stopped. A then truncates
to 0, writes 100 KiB and closes. B resumes, stats, reads, fsyncs, closes and unmounts.
B and a fresh mount C must both see exactly A's 100 KiB. The six original cells
cover the two offsets and all three histories of the original 1 MiB file.

Skipped (NOTRUN, exit 0) without /dev/fuse, fusermount3 or efs-fuse. EFS_K188_ROUNDS=6 files, one after the other.
"""
import hashlib, os, shutil, signal, sys, tempfile, time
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
OLD, NEW, MINE, FAR = 1024 * K, 100 * K, 4 * K, 500 * K
CASES = [(history, at) for at in (0, FAR) for history in ('A', 'A-truncated', 'B')]
ROUNDS = int(os.environ.get('EFS_K188_ROUNDS') or len(CASES))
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


def one(A, B, name, history, at):
    old, new, mine = content(name + 'old', OLD), content(name + 'new', NEW), content(name + 'mine', MINE)
    chunks = [b''] if history == 'B' else [b'x', old] if history == 'A-truncated' else [old]
    for data in chunks:  # the second open truncates
        with open(A.path / name, 'wb') as f:
            f.write(data)
    ino = os.stat(A.path / name).st_ino
    fd = os.open(B.path / name, os.O_RDWR)
    if history == 'B':
        assert os.pwrite(fd, old, 0) == OLD, f'SETUP {name}: B write of the whole file'
        os.fsync(fd)
    awaited(ino, OLD)
    assert os.pread(fd, OLD, 0) == old, f'SETUP {name}: B read'
    w = os.open(A.path / name, os.O_WRONLY)
    assert os.pwrite(fd, mine, at) == MINE, f'SETUP {name}: B write'
    B.p.send_signal(signal.SIGSTOP)  # B cannot issue a later flush while A truncates
    try:
        os.ftruncate(w, 0)
        assert os.pwrite(w, new, 0) == NEW, f'SETUP {name}: A write'
        os.close(w)
        # A's stat, not mgmt: a fork now would close its copy of fd, a flush into the stopped mount
        closed = os.stat(A.path / name).st_size
    finally:
        B.p.send_signal(signal.SIGCONT)
    want = NEW
    seen = os.fstat(fd).st_size
    got = os.pread(fd, OLD, 0)
    stale = sum(x == y for x, y in zip(got[NEW:FAR], old[NEW:FAR]))
    os.fsync(fd)
    synced, later = os.fstat(fd).st_size, os.pread(fd, OLD, 0)
    still = sum(x == y for x, y in zip(later[NEW:FAR], old[NEW:FAR]))
    os.close(fd)
    print(f'{name}: history={history} at={at} A stat after close={closed} B stat before fsync={seen} '
          f'B read={len(got)} old_bytes_100k_500k={stale} after fsync: B stat={synced} B read={len(later)} '
          f'old_bytes_100k_500k={still} member={member_size(ino)}', flush=True)
    assert closed == NEW, f'SETUP {name}: A stat after close={closed}, want {NEW}'
    ok = seen == synced == want and got == later == new
    return ino, new, None if ok else f'{name}: B before/after fsync sizes {seen}/{synced}, expected exact new bytes'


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
    files = {f'f{n}': one(A, B, f'f{n}', *CASES[n % len(CASES)]) for n in range(ROUNDS)}
    bad += [f[2] for f in files.values() if f[2]]
    B.close()  # nothing of B's is left to publish
    C = Mount(c, 3, 'c')
    for name, (ino, new, _) in files.items():
        want = NEW
        size = os.stat(C.path / name).st_size
        with open(C.path / name, 'rb') as f:
            data = f.read()
        ok = data == new
        line = f'{name}: C size={size} want={want} read={len(data)} member={member_size(ino)} exact={ok}'
        print(line, flush=True)
        if not (ok and size == want):
            bad.append(line)
    C.close()
    A.close()
finally:
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
assert not bad, f'K188 FAIL, {len(bad)} checks over {ROUNDS} files:\n' + '\n'.join(bad)
print(f'K188 flush after truncate: PASS ({ROUNDS} files)')
