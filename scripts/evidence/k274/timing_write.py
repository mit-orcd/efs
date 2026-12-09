#!/usr/bin/env python3
"""K274 timing writer. usage: timing_write.py prepare|run|check|rand|read FILE SHIFT MIB
rand: 4 KiB pwrite() at random 4 KiB offsets of the existing file (MIB/32 writes, so a 2 GiB file gets 65,536), then
fsync(); read: sequential 1 MiB pread() of the whole file (MIB of them); both print wall (and fsync) seconds.
run: MIB x 1 MiB pwrite() from a buffer SHIFT bytes past a page, then fsync(); prints wall and fsync seconds.
prepare: the same bytes from a page-aligned buffer (the file that run then rewrites). check: compare the bytes."""
import mmap, os, random, sys, time

mode, path, shift, mib = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
MB = 1 << 20
block = random.Random(274 if mode != 'prepare' else 1).getrandbits(8 * MB).to_bytes(MB, 'little')
if mode == 'read':
    fd = os.open(path, os.O_RDONLY)
    t0 = time.monotonic()
    for i in range(mib):
        assert len(os.pread(fd, MB, i * MB)) == MB
    print('wall=%.2f' % (time.monotonic() - t0))
    sys.exit()
if mode == 'rand':
    fd = os.open(path, os.O_WRONLY)
    rnd, small = random.Random(2740), block[:4096]
    t0 = time.monotonic()
    for i in range(mib // 32):
        assert os.pwrite(fd, small, rnd.randrange(mib * 256) * 4096) == 4096
    t1 = time.monotonic()
    os.fsync(fd)
    print('wall=%.2f fsync=%.2f' % (time.monotonic() - t0, time.monotonic() - t1))
    sys.exit()
if mode == 'check':
    with open(path, 'rb') as f:
        for i in range(mib):
            assert f.read(MB) == block, 'wrong bytes in MiB %d' % i
        assert not f.read(1), 'file too long'
    print('bytes ok')
    sys.exit()
m = mmap.mmap(-1, MB + 2 * mmap.PAGESIZE)
m[shift:shift + MB] = block
fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o644)
with memoryview(m) as v, v[shift:shift + MB] as buf:
    t0 = time.monotonic()
    for i in range(mib):
        assert os.pwrite(fd, buf, i * MB) == MB
    t1 = time.monotonic()
    os.fsync(fd)
    t2 = time.monotonic()
os.close(fd)
if mode == 'run':
    print('wall=%.2f fsync=%.2f' % (t2 - t0, t2 - t1))
