#!/usr/bin/env python3
"""K474 mounted: small separate pwrite()s into a stored chunk from a fresh mount; compare on a third mount.

Three members, plain build. Per round: mount A writes a patterned file, fsync(), unmounts; fresh mount B writes
512-byte pieces 3 KiB apart into one chunk, fsync(), close(); mount C reads and compares. Arms: prime = two writes into
chunk 0 first (a mount gets write caching at the file's third write()); read = B reads the chunk first (same
descriptor, "after" the priming writes, or "closed": another open, closed before); sync = fsync() after every 8 pieces; "three": read the chunk, then chunk 0 twice, no priming; "fail": the chunk's fragments are renamed aside on members
2 and 3 until the fsync(), and a pwrite() may fail EIO (not counted); "whole": one write() of the whole chunk instead of the pieces; "two": a second thread writes 40 more pieces of the chunk while the first
writes and fsync()s; "tdown"/"tdownup": the priming writes go into the chunk, then ftruncate() into it (and back up), pieces
2 KiB apart; "tnone" is their control without ftruncate(); "grow": a one-chunk file extended by ftruncate(), pieces
into a chunk with nothing stored; "steady": 64 pieces 0.25 s apart, so that any background flush falls between them. Per round the output gives
the wrong bytes, the zeros among them, how often B's trace shows the chunk snapshotted for a flush, and whether the
entry went UNCOND. K474_ARMS (names, comma separated) and K474_ROUNDS choose. Needs FUSE and EFS_STORE_ROOT."""
import errno, hashlib, os, sys, tempfile, threading, time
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
    'reads3':         (1, 4, 40, 0, 'three', 0),
    'fail40':         (1, 4, 40, 0, 'fail', 0),
    'whole':          (1, 4, 1, 2, 'whole', 0),
    'sync8two':       (1, 4, 40, 2, 'two', 8),
    'tdown':          (1, 4, 40, 2, 'tdown', 0),
    'tnone':          (1, 4, 40, 2, 'tnone', 0),
    'tdownup':        (1, 4, 40, 2, 'tdownup', 0),
    'grow':           (2, 1, 40, 2, 'grow', 0),
    'steady':         (1, 4, 64, 2, 'steady', 0),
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
    refused = []
    at = ci * BLK
    if read == 'closed':
        with open(b.path / cell, 'rb') as f:
            assert os.pread(f.fileno(), BLK, at) == old[at:at + BLK]
    fd = os.open(b.path / cell, os.O_RDWR)
    try:
        if read == 'same':
            assert os.pread(fd, BLK, at) == old[at:at + BLK]
        if read == 'three':  # the third data operation asks for write caching; no write() before it
            assert os.pread(fd, BLK, at) == old[at:at + BLK]
            for _ in range(2):
                assert os.pread(fd, BLK, 0) == old[:BLK]
        ino = os.fstat(fd).st_ino
        sub = '/'.join(f'{ino:020d}'[j:j + 4] for j in range(0, 20, 4))
        moved = [f for i in (2, 3) for f in (c.dir / f'n{i}' / 'data').glob(f'exports/*/{sub}/*/{ci}.*')] \
            if read == 'fail' else []
        assert len(moved) == (2 if read == 'fail' else 0), f'{cell}: fragments {moved}'
        aside = [c.dir / f'{cell}.aside{k}' for k in range(len(moved))]  # <ino>/<lane>/<chunk>.<fragment>.<generation>
        for f, to in zip(moved, aside):
            f.rename(to)
        cut = read in ('tdown', 'tnone', 'tdownup')  # the priming writes go into the chunk itself: the mount has its row
        for off in [(at if cut else 0) + 1 + 2 * k for k in range(prime)]:
            os.pwrite(fd, b'Z', off)
            want[off] = ord('Z')
        if read in ('tdown', 'tdownup'):
            os.ftruncate(fd, at + 100 * 1024)
            del want[at + 100 * 1024:]
        if read in ('tdownup', 'grow'):
            os.ftruncate(fd, chunks * BLK if read == 'tdownup' else 4 * BLK)
            want.extend(bytes((chunks if read == 'tdownup' else 4) * BLK - len(want)))
        if read == 'after':
            assert os.pread(fd, BLK, at) == old[at:at + BLK]
        if read == 'whole':  # the advice: the whole part by one write()
            assert os.pwrite(fd, b'Z' * BLK, at) == BLK
            want[at:at + BLK] = b'Z' * BLK
            n = 0
        other = None
        if read == 'two':  # a second thread writes the same chunk, between the first one's pieces, without fsync()
            def second():
                for k in range(n):
                    off = at + 1536 + k * 3072
                    os.pwrite(fd, b'Y' * 512, off)
                    want[off:off + 512] = b'Y' * 512
            other = threading.Thread(target=second)
        for k in range(n):
            off = at + k * (2048 if cut or read == 'steady' else 3072)
            if read == 'steady':  # an ordinary program: no fsync(), pieces arriving for 16 s
                time.sleep(0.25)
            try:
                os.pwrite(fd, b'Z' * 512, off)
                want[off:off + 512] = b'Z' * 512
            except OSError as e:
                assert read == 'fail' and e.errno == errno.EIO, e
                refused.append(off)
            if other and k == every - 1:  # its pieces arrive while the first fsync() publishes a chunk with no base
                other.start()
            if every and k % every == every - 1:
                os.fsync(fd)
        for f, to in zip(moved, aside):
            to.rename(f)
        os.fsync(fd)
        if other:
            other.join()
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
    print(f'{cell}: wrong {bad} zero {zeros} snapshots {snaps} uncond {int(uncond)} refused {len(refused)}', flush=True)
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
