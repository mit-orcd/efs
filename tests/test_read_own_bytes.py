#!/usr/bin/env python3
"""A read keeps returning this client's unflushed bytes after another client published a write to the same range.

Three members on loopback (tests/k33_daemons.py), mounts A (node 1) and B (node 2). A writes a 1 MiB file; B holds it
open and writes 4 KiB at offset 0 without fsync. While B is stopped (SIGSTOP), A overwrites the first 8 KiB or 100 KiB
and closes. B then reads: its own 4 KiB, then A's bytes, then the old ones. Reads longer than B's own write are
repeated, because the first is answered from a fetch and later ones from the read cache. Before the fix the later ones
returned A's bytes where B's pwrite() had returned. B is tests/faults/mapttl-client with a freshness of 0 ms, so its
first read already sees A's write and the 200 ms the product trusts a pulled mapping is not waited for.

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
    B.p.send_signal(signal.SIGSTOP)  # B's data stays unpublished while A writes
    try:
        assert os.pread(w, MINE, 0) == old[:MINE], f'SETUP {name}: B published before A wrote'
        assert os.pwrite(w, peer, 0) == n, f'SETUP {name}: A write'
        os.close(w)
    finally:
        B.p.send_signal(signal.SIGCONT)
    got = os.pread(fd, 2 * MINE, 0)
    assert got == view[:2 * MINE], f'{name}: first read of B after the write of A: byte 0 is {got[0]}'
    for off, length in ((0, 2 * MINE), (0, 2 * MINE), (0, SIZE), (0, SIZE), (0, 2 * MINE), (MINE // 2, MINE),
                        (0, 128 * K), (0, MINE)):
        got = os.pread(fd, length, off)
        assert got == view[off:off + length], f'{name}: B pread({length}, {off}) lost its own bytes (byte 0 is {got[0]})'
    with open(A.path / name, 'rb') as f:
        assert f.read(MINE) == peer[:MINE], f'SETUP {name}: B published its data before it read'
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
        B = Mount(c, 2, 'b', env=dict(env, EFS_FAULT_MAP_TTL_MS='0'))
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
