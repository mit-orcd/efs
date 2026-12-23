#!/usr/bin/env python3
"""K474 mounted: one-byte pwrite()s 2 KiB apart into a stored chunk, fsync(), then read on another mount.

Three members, plain build. A mount gets write caching from a file's third write(), so two writes come first.
fresh: two priming writes into chunk 0, then the pieces into chunk 100, whose row this mount never pulled. No fault.
fresh-chunk1: the same with chunk 1. fresh-same: no priming, the pieces into chunk 0 of a new mount. unreadable: a 128 KiB file whose chunk 0 fragment
directory is renamed aside on members 2 and 3 (this run's own stores) until just before fsync(); the two write-through
pwrite()s fail and are not counted. 32 cached pieces are the control of each. Needs FUSE and EFS_STORE_ROOT."""
import os, sys, tempfile
from pathlib import Path
from k33_daemons import Cluster, Mount, payload

BLK = 1 << 17
work = Path(tempfile.mkdtemp(prefix='efs-k474-', dir=os.environ.get('TMPDIR')))
env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
c = Cluster(work, 'k474', [1, 2, 3], env)
failed = []


def run(cell, size, at, unreadable, prime, n, writer):
    old = payload(cell, size)
    with open(maker.path / cell, 'wb') as f:
        f.write(old)
        os.fsync(f.fileno())
    ino = os.stat(maker.path / cell).st_ino
    fd = os.open(writer.path / cell, os.O_RDWR)
    want = bytearray(old)
    moved = []
    err = []

    def piece(off):
        try:
            os.pwrite(fd, b'Z', off)
            want[off] = ord('Z')
        except OSError as e:
            err.append(f'pwrite at {off}: {e.strerror}')
    try:
        if unreadable:
            for i in (2, 3):
                sub = '/'.join(f'{ino:020d}'[j:j + 4] for j in range(0, 20, 4))
                for d in (c.dir / f'n{i}' / 'data').glob(f'exports/*/{sub}/0'):
                    d.rename(d.with_name('0.aside'))
                    moved.append(d)
            assert len(moved) == 2, f'{cell}: fragment directories {moved}'
        for k in range(prime):
            piece(1 + 2 * k)
        for k in range(n):
            piece(at + k * 2048)
    finally:
        for d in moved:
            if d.exists():  # a PUT made a new one meanwhile
                for f in d.with_name('0.aside').iterdir(): f.rename(d / f.name)
            else:
                d.with_name('0.aside').rename(d)
    for op in (os.fsync, os.close):
        try:
            op(fd)
        except OSError as e:
            err.append(f'{op.__name__}: {e}')
    reader = Mount(c, 3, f'r-{cell}')
    seen = (reader.path / cell).read_bytes()
    reader.close()
    bad = sum(a != b for a, b in zip(seen, want)) + abs(len(seen) - len(want))
    zeros = sum(a == 0 and b != 0 for a, b in zip(seen, want))
    print(f'{cell}: {n} pieces, {len(err)} refused {err[:1]}, second mount {bad} wrong bytes ({zeros} zero)', flush=True)
    if bad:
        failed.append(cell)


try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_members([1, 2, 3], 3)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    maker = Mount(c, 1, 'maker')
    far = 100 * BLK
    for cell, size, at, unreadable, prime, n in (
            ('fresh-32', far + BLK, far, False, 2, 32), ('fresh-33', far + BLK, far, False, 2, 33),
            ('fresh-chunk1-33', 2 * BLK, BLK, False, 2, 33),
            ('fresh-same-35', BLK, 0, False, 0, 35),
            ('unreadable-34', BLK, 0, True, 0, 34), ('unreadable-35', BLK, 0, True, 0, 35)):
        w = Mount(c, 1, f'w-{cell}', env={**env, 'EFS_DCACHE_TRACE': '1'})
        run(cell, size, at, unreadable, prime, n, w)
        w.close()
finally:
    c.stop_all()
print('K474 mounted', f'FAIL (silent wrong bytes): {failed}' if failed else 'no silent wrong bytes')
sys.exit(bool(failed))
