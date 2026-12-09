#!/usr/bin/env python3
"""K269 mounted: a member answers a repeated GETATTR from its last reduction. Another mount must never see it late.

1,000 rounds on three private loopback members: mount B stat()s (so a stored answer exists), mount A changes the file
(write() at the end, an overwrite, or ftruncate()) and fsync()s, then mount B at once stat()s and read()s: st_size,
st_mtime_ns and the bytes are the new ones. Leadership moves three times and one member restarts on the way. The
members' stat_hit counter must show the table was used. EFS_STORE_ROOT puts the stores somewhere else than TMPDIR."""
import mmap, os, re, shutil, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, Mount, fuse_ok, place_leaders

ROUNDS, BLOCK, BASE = 1000, 4096, 8 << 20
MOVES = {ROUNDS // 4: 2, ROUNDS // 2: 3, ROUNDS * 3 // 4: 1}  # leadership to this member

if not fuse_ok():
    print('SKIP: no FUSE')
    sys.exit(0)
work = Path(tempfile.mkdtemp(prefix='efs-k269-', dir=os.environ.get('TMPDIR')))
stores = Path(tempfile.mkdtemp(prefix='efs-k269-n-', dir=os.environ.get('EFS_STORE_ROOT') or work))
env = dict(os.environ, EFS_TRANSPORT=os.environ.get('EFS_TRANSPORT') or 'tcp', EFS_READ_PROF='1')
c = Cluster(work, 'c', [1, 2, 3], env)
passed = False
try:
    for i in (1, 2, 3):
        c.start(i, join=1 if i > 1 else None, store=str(stores / f'n{i}'))
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    a, b = Mount(c, 1, 'a'), Mount(c, 2, 'b')
    fa = os.open(a.path / 'f', os.O_RDWR | os.O_CREAT, 0o644)
    os.pwrite(fa, os.urandom(BASE), 0)  # 64 write lanes
    os.fsync(fa)
    fb = os.open(b.path / 'f', os.O_RDONLY | os.O_DIRECT)
    buf = mmap.mmap(-1, BLOCK)
    size = BASE
    for n in range(ROUNDS):
        if n in MOVES:
            place_leaders(c, MOVES[n])
        if n == ROUNDS * 3 // 5:
            c.stop(3)
            c.start(3, join=1, store=str(stores / 'n3'))
            c.wait_log(3, r'raft-host: up ')
        before = os.stat(b.path / 'f')
        before = os.stat(b.path / 'f')
        assert before.st_size == size, (n, 'before', before.st_size, size)
        data = (b'%08d' % n) * (BLOCK // 8)
        shrink = n % 50 == 9  # only 20: ftruncate() returns EBUSY after dozens of shrinks of one file, on any build
        if shrink:
            at, size = size - 2 * BLOCK, size - BLOCK
            os.ftruncate(fa, size)
        else:
            at = 0 if n % 10 == 4 else size
            os.pwrite(fa, data, at)
            size = max(size, at + BLOCK)
        os.fsync(fa)
        st = os.stat(b.path / 'f')
        assert st.st_size == size, (n, 'stat() shows an old st_size', st.st_size, size)
        assert st.st_mtime_ns > before.st_mtime_ns, (n, 'stat() shows an old st_mtime', st.st_mtime_ns)
        if not shrink:
            assert os.preadv(fb, [buf], at) == BLOCK and buf[:] == data, (n, 'read() shows old bytes or an old EOF')
        else:
            assert os.preadv(fb, [buf], size) == 0, (n, 'read() past the new EOF returned bytes')
    for _ in range(3000):  # enough GETATTRs for one more counter line
        assert os.stat(b.path / 'f').st_size == size
    hits = 0
    for i in (1, 2, 3):
        found = re.findall(r'stat_hit=(\d+) stat_miss=(\d+)', c.log(i))
        if found:
            print(f'member {i}: stat_hit={found[-1][0]} stat_miss={found[-1][1]}')
            hits += int(found[-1][0])
    assert hits >= ROUNDS, f'the stored answer was hardly used: {hits} hits'
    os.close(fa)
    os.close(fb)
    passed = True
    print(f'PASS: {ROUNDS} rounds, never an old size, mtime or byte on the other mount; {hits} hits seen')
finally:
    c.stop_all()
    if passed:
        shutil.rmtree(stores)
        shutil.rmtree(work)
    else:
        print(f'kept {work} {stores}', file=sys.stderr)
