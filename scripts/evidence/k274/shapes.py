#!/usr/bin/env python3
"""K274: which write() shapes read a chunk's old data. usage: shapes.py TREE STORE MOUNTS
TREE is built after probe.py; STORE a new directory on the data volume; MOUNTS a new directory for mount points.
Each shape runs warm (on the mount that wrote the old file) and cold (a new mount that has not read it); the bytes are
then compared on a further new mount."""
import mmap, os, random, re, sys, time
from collections import Counter
from pathlib import Path

CS, MB = 128 * 1024, 1 << 20
RND = random.Random(274)


def data(n):
    return RND.getrandbits(8 * n).to_bytes(n, 'little')


def pw(fd, b, off, shift=0):
    """pwrite from a buffer `shift` bytes past a page boundary (0: as dd; 16: as a large malloc())."""
    m = mmap.mmap(-1, len(b) + 2 * mmap.PAGESIZE)
    m[shift:shift + len(b)] = b
    with memoryview(m) as v, v[shift:shift + len(b)] as part:
        assert os.pwrite(fd, part, off) == len(b)
    m.close()


class Ref:
    def __init__(self, b=b''):
        self.b = bytearray(b)

    def put(self, fd, b, off, shift=0):
        pw(fd, b, off, shift)
        if len(self.b) < off + len(b):
            self.b.extend(bytes(off + len(b) - len(self.b)))
        self.b[off:off + len(b)] = b


def mib(shift, start=0):
    def go(fd, ref):
        for i in range(8):
            ref.put(fd, data(MB), start + i * MB, shift)
    return go


def one(n, off):
    return lambda fd, ref: ref.put(fd, data(n), off)


def after_trunc(then):
    def go(fd, ref):
        os.ftruncate(fd, 0)
        ref.b = bytearray()
        then(fd, ref)
    return go


def nine(fd, ref):
    for i in range(9):
        ref.put(fd, data(1), 100 + 1000 * i)


def burst(fd, ref):
    # three first, since a mount asks for cache rights at the third use (K236); then 40 disjoint ranges in one go
    for i in range(3):
        ref.put(fd, data(1), CS - 8 - 2 * i)
    bs = [data(1) for _ in range(40)]
    for i, b in enumerate(bs):
        assert os.pwrite(fd, b, 100 + 1000 * i) == 1
        ref.b[100 + 1000 * i] = b[0]


def halves(fd, ref):
    for i in range(3):
        ref.put(fd, data(1), 5 * CS + i)
    for i in range(8):  # 8 chunks, each as two 64 KiB pwrite()s
        ref.put(fd, data(CS // 2), i * CS)
        ref.put(fd, data(CS // 2), i * CS + CS // 2)


def over_span(fd, ref):
    ref.put(fd, data(4096), CS + 4096)  # published on its own: a live span on the chunk
    os.fsync(fd)
    for i in range(3):
        ref.put(fd, data(1), 5 * CS + i)
    ref.put(fd, data(CS // 2), CS)
    ref.put(fd, data(CS // 2), CS + CS // 2)


# name, size of the old file (0: new file), writes
SHAPES = [
    ('new, 1 MiB x8, page-aligned buffer', 0, mib(0)),
    ('new, 1 MiB x8, buffer 16 bytes past a page', 0, mib(16)),
    ('rewrite, 1 MiB x8, page-aligned buffer', 8 * MB, mib(0)),
    ('rewrite, 1 MiB x8, buffer 16 bytes past a page', 8 * MB, mib(16)),
    ('rewrite, 1 MiB x8, file offset +4 KiB', 9 * MB, mib(0, 4096)),
    ('rewrite, one 128 KiB aligned', MB, one(CS, CS)),
    ('rewrite, one 4 KiB', MB, one(4096, CS)),
    ('ftruncate(0), 1 MiB x8', 8 * MB, after_trunc(mib(0))),
    ('ftruncate(0), one 4 KiB at 128 KiB', MB, after_trunc(one(4096, CS))),
    ('nine 1-byte pwrite() in one old chunk', MB, nine),
    ('40 disjoint 1-byte pwrite() in one old chunk', MB, burst),
    ('8 chunks, each as two 64 KiB pwrite()', 2 * MB, halves),
    ('4 KiB + fsync (a span), then two 64 KiB over it', MB, over_span),
]


def count(text, ino):
    c, us = Counter(), Counter()
    for line in text.splitlines():
        m = re.search(r'k274 (\w+) (?:site=(\w+) )?ino=%d (.*)' % ino, line)
        if not m:
            continue
        kind = m.group(2) or m.group(1)
        if kind == 'row':
            kind = 'row-absent' if 'absent=1' in m.group(3) else 'row'
        c[kind] += 1
        t = re.search(r'us=(\d+)', m.group(3))
        if t:
            us[kind] += int(t.group(1))
    return c, us


def fmt(c, us):
    return ' '.join('%s=%d%s' % (k, c[k], '(%.1fms)' % (us[k] / 1000) if k in us else '') for k in sorted(c))


def main(tree, store, mounts):
    sys.path.insert(0, str(tree / 'tests'))
    sys.path.insert(0, str(tree / 'scripts/evidence/k257'))
    import k33_daemons, drive
    from k33_daemons import Cluster, Mount
    k33_daemons.EFSD, k33_daemons.FUSE = tree / 'efsd', tree / 'efs-fuse'
    store.mkdir()
    mounts.mkdir()
    env = dict(os.environ, EFS_TRANSPORT='tcp')
    c = Cluster(store, 'c', [1, 2, 3], env)
    made = [0]

    def mount():
        made[0] += 1
        real, c.dir = c.dir, mounts
        try:
            return Mount(c, 1, 'm%d' % made[0], env=env)
        finally:
            c.dir = real

    def check(name, ref):
        m = mount()
        got = (m.path / name).read_bytes()
        m.close()
        if got == ref.b:
            return 'bytes ok'
        bad = [i for i in range(min(len(got), len(ref.b))) if got[i] != ref.b[i]]
        return 'WRONG BYTES: size %d want %d, %d differ, first at %s, got zero there: %s' % (
            len(got), len(ref.b), len(bad), bad[:1], bool(bad) and got[bad[0]] == 0)

    try:
        c.start(1, quota='20G'); c.start(2, join=1, quota='20G'); c.start(3, join=1, quota='20G')
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        k = 0
        only = os.environ.get('ONLY', '')
        for title, size, writes in [x for x in SHAPES if only in x[0]]:
            for temp in (('warm', 'cold') if size else ('',)):
                k += 1
                name = 'f%d' % k
                a = mount()
                ref = Ref(data(size) if size else b'')
                if size:
                    fd = os.open(a.path / name, os.O_WRONLY | os.O_CREAT, 0o644)
                    for off in range(0, size, MB):
                        pw(fd, bytes(ref.b[off:off + MB]), off)
                    os.fsync(fd)
                    os.close(fd)
                w = a if temp != 'cold' else mount()
                fd = os.open(w.path / name, os.O_RDWR | os.O_CREAT, 0o644)
                ino = os.fstat(fd).st_ino
                mark = len(w.text())
                writes(fd, ref)
                os.fsync(fd)
                os.close(fd)
                time.sleep(0.3)
                got = count(w.text()[mark:], ino)
                for m in {a, w}:
                    m.close()
                print('%-48s %-4s %s | %s' % (title, temp, fmt(*got), check(name, ref)), flush=True)

        if only:
            return

        # a second mount (B) writes and fsync()s between A's use of the file and A's write
        for title, size, writes in (('after B, A writes 128 KiB aligned', MB, one(CS, CS)),
                                    ('after B, A writes 4 KiB', MB, one(4096, CS))):
            k += 1
            name = 'f%d' % k
            a, ref = mount(), Ref(data(size))
            fd = os.open(a.path / name, os.O_RDWR | os.O_CREAT, 0o644)
            pw(fd, bytes(ref.b), 0)
            os.fsync(fd)
            b = mount()
            fb = os.open(b.path / name, os.O_RDWR)
            ref.put(fb, data(CS), CS)
            os.fsync(fb)
            os.close(fb)
            ino, mark = os.fstat(fd).st_ino, len(a.text())
            writes(fd, ref)
            os.fsync(fd)
            os.close(fd)
            time.sleep(0.3)
            got = count(a.text()[mark:], ino)
            a.close()
            b.close()
            print('%-48s %-4s %s | %s' % (title, '', fmt(*got), check(name, ref)), flush=True)

        # the nine-range case with a peer's write between A's first range and A's fsync()
        k += 1
        name = 'f%d' % k
        a, ref = mount(), Ref(data(MB))
        fd = os.open(a.path / name, os.O_RDWR | os.O_CREAT, 0o644)
        pw(fd, bytes(ref.b), 0)
        os.fsync(fd)
        ref.put(fd, data(1), CS + 100)
        b = mount()
        fb = os.open(b.path / name, os.O_RDWR)
        ref.put(fb, data(4096), CS + 65536)
        os.fsync(fb)
        os.close(fb)
        ino, mark = os.fstat(fd).st_ino, len(a.text())
        for i in range(1, 9):
            ref.put(fd, data(1), CS + 100 + 1000 * i)
        os.fsync(fd)
        os.close(fd)
        time.sleep(0.3)
        got = count(a.text()[mark:], ino)
        a.close()
        b.close()
        print('%-48s %-4s %s | %s' % ('A 1 byte, B 4 KiB fsync, A 8 more bytes, fsync', '', fmt(*got), check(name, ref)))

        # K257's own two shapes, its own writer (Python bytes buffers), 4 calls after the creating one
        for shape in ('sparse256', '64m'):
            a = mount()
            f = a.path / ('k257-' + shape)
            drive.writer(str(f), shape, 0)
            ino, mark = os.stat(f).st_ino, len(a.text())
            drive.writer(str(f), shape, 4)  # 5 rewrites of the existing file
            time.sleep(0.3)
            text = a.text()[mark:]
            a.close()
            reqs = Counter(int(x) for x in re.findall(r'k274 req ino=%d off=\d+ len=(\d+)' % ino, text))
            parts = Counter(int(x) for x in re.findall(r'k274 part ino=%d ci=\d+ into=\d+ n=(\d+)' % ino, text))
            print('K257 %-10s 5 rewrites: request sizes %s part pieces %s | %s' % (
                shape, dict(reqs), dict(parts), fmt(*count(text, ino))), flush=True)
    finally:
        c.stop_all()


if __name__ == '__main__':
    main(*(Path(x).resolve() for x in sys.argv[1:4]))
