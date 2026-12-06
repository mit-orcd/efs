#!/usr/bin/env python3
"""Four mounted read-your-own-write cases after overlapping completed peer writes.

B optionally warms the 1 MiB image, writes the first 4 KiB and stops. A reads B's
bytes, overwrites the first 8 or 100 KiB and closes. B resumes, observes A, writes
its own first 4 KiB again, then checks the original sequence of repeated and partial
reads. A's next read must see the final B write even before B calls fsync.

Skipped (NOTRUN, exit 0) without /dev/fuse, fusermount3 or efs-fuse.
"""
import os, shutil, signal, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount, EFSD, MGMT, fuse_ok  # noqa: E402

TTL_CLIENT = Path(__file__).resolve().parents[1] / 'tests/faults/mapttl-client'
for binary in (EFSD, MGMT, TTL_CLIENT):
    if not binary.exists():
        sys.exit(f'{binary} missing: build it with make')
if not fuse_ok():
    print('own unflushed bytes beside a peer write: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
    sys.exit(0)

K = 1024
SIZE, MINE = 1024 * K, 4 * K
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'


def one(A, B, name, read_first, n):
    old, mine, peer = b'\x07' * SIZE, b'\x09' * MINE, b'\x05' * n
    view = mine + peer[MINE:] + old[n:]
    with open(A.path / name, 'wb') as f:
        f.write(old)
    fd = os.open(B.path / name, os.O_RDWR)
    if read_first:
        assert os.pread(fd, SIZE, 0) == old, f'SETUP {name}: B read'
    w = os.open(A.path / name, os.O_RDWR)
    assert os.pwrite(fd, mine, 0) == MINE, f'SETUP {name}: B write'
    ino = os.fstat(fd).st_ino
    mark = len(B.text())
    B.p.send_signal(signal.SIGSTOP)  # A must see B’s completed write even while B is stopped
    try:
        assert os.pread(w, MINE, 0) == mine, f'{name}: A missed B’s acknowledged write'
        assert os.pwrite(w, peer, 0) == n, f'SETUP {name}: A write'
        os.close(w)
    finally:
        B.p.send_signal(signal.SIGCONT)
    B.wait_log(rf'(?s)\A.{{{mark}}}.*delegation observe ino={ino} .*phase=2 owner=1')
    assert os.pread(fd, n, 0) == peer, f'{name}: B missed A’s later write'
    assert os.pwrite(fd, mine, 0) == MINE
    got = os.pread(fd, 2 * MINE, 0)
    assert got == view[:2 * MINE], f'{name}: first read of B after the write of A: byte 0 is {got[0]}'
    for off, length in ((0, 2 * MINE), (0, 2 * MINE), (0, SIZE), (0, SIZE), (0, 2 * MINE), (MINE // 2, MINE),
                        (0, 128 * K), (0, MINE)):
        got = os.pread(fd, length, off)
        assert got == view[off:off + length], f'{name}: B pread({length}, {off}) lost its own bytes (byte 0 is {got[0]})'
    with open(A.path / name, 'rb') as f:
        assert f.read(MINE) == mine, f'{name}: A missed B’s final write'
    os.fsync(fd)
    os.close(fd)
    print(f'{name}: read_first={read_first}, A wrote {n}: PASS', flush=True)


work = Path(tempfile.mkdtemp(prefix='efs-own-', dir=os.environ.get('TMPDIR')))
c = Cluster(work, 'own', [1, 2, 3], env)
bad = []
try:
    c.start(1)
    for i in (2, 3):
        c.start(i, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    A = Mount(c, 1, 'a')
    k33_daemons.FUSE, normal = TTL_CLIENT, k33_daemons.FUSE
    try:
        B = Mount(c, 2, 'b', env=dict(env, EFS_FAULT_MAP_TTL_MS='0', EFS_DCACHE_TRACE='1'))
    finally:
        k33_daemons.FUSE = normal
    cases = [(read_first, n) for read_first in (True, False) for n in (2 * MINE, 100 * K)]
    for i, case in enumerate(cases):
        try:
            one(A, B, f'f{i}', *case)
        except AssertionError as e:
            if str(e).startswith('SETUP'):
                raise
            bad.append(f'{case}: {e}')
            print(bad[-1], flush=True)
    B.close()
    A.close()
finally:
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
assert not bad, f'own bytes FAIL, {len(bad)} of 4 cases:\n' + '\n'.join(bad)
print('own unflushed bytes beside a peer write: PASS (4 cases)')
