#!/usr/bin/env python3
"""K474 mounted: small separate pwrite()s into a stored chunk from a fresh mount; compare on a third mount.

Three members, plain build. Per round: mount A writes a patterned file, fsync(), unmounts; fresh mount B writes
512-byte pieces 3 KiB apart into one chunk, fsync(), close(); mount C reads and compares. Arms: prime = two writes into
chunk 0 first (a mount gets write caching at the file's third write()); read = B reads the chunk first (same
descriptor, "after" the priming writes, or "closed": another open, closed before); sync = fsync() after every 8 pieces. Per round the output gives
the wrong bytes, the zeros among them, how often B's trace shows the chunk snapshotted for a flush, and whether the
entry went UNCOND. K474_ARMS (names, comma separated) and K474_ROUNDS choose. Needs FUSE and EFS_STORE_ROOT."""
import hashlib, os, sys, tempfile
from pathlib import Path
from k33_daemons import Cluster, Mount, payload

BLK = 1 << 17
# name: (chunk, chunks in the file, pieces, priming writes, read before, fsync every)
ARMS = {
    'plain40':        (1, 4, 40, 0, '', 0),
    'prime40':        (1, 4, 40, 2, '', 0),
    'prime32':        (1, 4, 32, 2, '', 0),
    'prime40-chunk0': (0, 4, 40, 2, '', 0),
    'read40':         (1, 4, 40, 2, 'same', 0),
    'readclosed40':   (1, 4, 40, 2, 'closed', 0),
    'primeread40':    (1, 4, 40, 2, 'after', 0),
    'readnoprime40':  (1, 4, 40, 0, 'same', 0),
    'sync8':          (1, 4, 40, 2, '', 8),
    'far40':          (100, 101, 40, 0, '', 0),
}
names = os.environ.get('K474_ARMS', ','.join(ARMS)).split(',')
rounds = int(os.environ.get('K474_ROUNDS', '1'))
work = Path(tempfile.mkdtemp(prefix='efs-k474-', dir=os.environ.get('TMPDIR')))
env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
c = Cluster(work, 'k474', [1, 2, 3], env)
lost = {}


def run(arm, cell):
    ci, chunks, n, prime, read, every = ARMS[arm]
    old = payload(cell, chunks * BLK)
    a = Mount(c, 1, f'a-{cell}')
    with open(a.path / cell, 'wb') as f:
        f.write(old)
        f.flush()
        os.fsync(f.fileno())
    a.close()
    b = Mount(c, 1, f'b-{cell}', env={**env, 'EFS_DCACHE_TRACE': '1'})
    want = bytearray(old)
    at = ci * BLK
    if read == 'closed':
        with open(b.path / cell, 'rb') as f:
            assert os.pread(f.fileno(), BLK, at) == old[at:at + BLK]
    fd = os.open(b.path / cell, os.O_RDWR)
    try:
        if read == 'same':
            assert os.pread(fd, BLK, at) == old[at:at + BLK]
        for off in [1 + 2 * k for k in range(prime)]:
            os.pwrite(fd, b'Z', off)
            want[off] = ord('Z')
        if read == 'after':
            assert os.pread(fd, BLK, at) == old[at:at + BLK]
        for k in range(n):
            off = at + k * 3072
            os.pwrite(fd, b'Z' * 512, off)
            want[off:off + 512] = b'Z' * 512
            if every and k % every == every - 1:
                os.fsync(fd)
        os.fsync(fd)
    finally:
        os.close(fd)
    b.close()
    trace = [l for l in b.text().splitlines() if f' ci={ci} ' in l]
    snaps = sum(' snap-' in l for l in trace)
    uncond = any('bg=ffffffffffffffff' in l for l in trace)
    r = Mount(c, 3, f'c-{cell}')
    seen = (r.path / cell).read_bytes()
    r.close()
    same = hashlib.sha256(seen).digest() == hashlib.sha256(bytes(want)).digest()
    bad = sum(x != y for x, y in zip(seen, want)) + abs(len(seen) - len(want))
    zeros = sum(x == 0 and y != 0 for x, y in zip(seen, want))
    assert same == (bad == 0)
    print(f'{cell}: wrong {bad} zero {zeros} snapshots {snaps} uncond {int(uncond)}', flush=True)
    lost.setdefault(arm, []).append(bad)


try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_members([1, 2, 3], 3)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    for r in range(rounds):
        for arm in names:
            run(arm, f'{arm}-{r}')
finally:
    c.stop_all()
    for arm, v in lost.items():
        print(f'K474 {arm}: {sum(map(bool, v))} of {len(v)} rounds lost, wrong bytes {sorted(set(v))}')
bad = [a for a, v in lost.items() if any(v)]
print('K474 mounted', f'FAIL (silent wrong bytes): {bad}' if bad else 'PASS')
sys.exit(bool(bad))
