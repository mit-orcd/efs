#!/usr/bin/env python3
"""K274 on real daemons: a chunk the mount rewrites in two pieces is stored without reading its old data inside write()
(a lazy entry), beside a second mount. Every round's bytes are compared on a further mount made for that round, and the
mount's trace (EFS_DCACHE_TRACE) says whether the deferred path was taken: `lazy-store` when the first piece was kept
without its base, `lazy-settle` when the ranges came to cover the chunk first, `base-skip` for a flush that then read
nothing.

usage: test_k274_lazy_two_mounts.py [TREE]   (TREE: built with make EFS_FAULTS=1 all tests/faults/efsd; K274_ROUNDS=200)

Every chunk starts with a live span (4 KiB write + fsync()); A has cache rights; its first piece is 64 KiB at offset 0.
  halves    A writes both halves, fsync(): lazy-store, lazy-settle, base-skip, none of the flush reads.
  split     the first piece is all but the last 16 bytes, the second the last 16: the shape of a 1 MiB write() from an
            unaligned buffer.
  gapread   A reads the gap through its own fd (old bytes from the members, its own half over them), then writes the
            second half: lazy-store, lazy-settle.
  mmap      the same read through a mapping.
  never     A writes the first half only and fsync()s: the flush reads the rest; bytes are old + the half.
  fsync     A fsync()s between the halves: the first flush reads (the bytes are needed), the second half is patched.
  peer      B reads the chunk, then writes and fsync()s it, between A's halves (B's open() recalls A's rights, so A
            flushes the first half and reads for it): the lazy entry meets the recall.
  unlink    A unlinks the file after the first half and reads the gap through its fd: the old bytes.
  truncate  A truncates the file to one byte past its first half, then writes the second half over the rest.
  disjoint  after the first half A writes 40 one-byte pieces at distinct places (the ninth range would collapse an
            entry that holds zeros to UNCOND): old bytes everywhere else.
Skipped (NOTRUN) without FUSE or a fault build.
"""
import os
import re
import sys
import tempfile
import mmap
import threading
from pathlib import Path

import k33_daemons as k

tree = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]).resolve()
k.EFSD, k.FUSE, k.MGMT = tree / 'tests/faults/efsd', tree / 'efs-fuse', tree / 'efs-mgmt'
if not k.EFSD.exists() or not k.fuse_ok():
    print('NOTRUN: K274 two mounts needs FUSE and make EFS_FAULTS=1 all tests/faults/efsd')
    raise SystemExit(0)
CS, H, SPAN = 128 * 1024, 64 * 1024, 4096
ROUNDS = int(os.environ.get('K274_ROUNDS', '200'))
CASES = os.environ.get('K274_CASES', 'halves split gapread mmap never fsync peer unlink truncate disjoint').split()
work = Path(tempfile.mkdtemp(prefix='efs-k274l-', dir=os.environ.get('TMPDIR')))
env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
env.setdefault('EFS_TRANSPORT', 'tcp')
c = k.Cluster(work, 'c', [1, 2, 3], env)


def pay(case, i, tag, n):
    return k.payload('%s-%d-%s' % (case, i, tag), n)


def seen(m, ino, mark, key):
    return len(re.findall(r'ino=%d ci=0 %s' % (ino, key), m.text()[mark:]))


def create(m, name, case, i, size=CS):
    fd = os.open(m.path / name, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
    old = pay(case, i, 'old', size)
    assert os.pwrite(fd, old, 0) == size
    os.fsync(fd)
    image = bytearray(old)
    if size == CS:
        span = pay(case, i, 'span', SPAN)
        assert os.pwrite(fd, span, SPAN) == SPAN
        os.fsync(fd)
        image[SPAN:2 * SPAN] = span
    for j in range(3):  # a mount asks for cache rights at its third use of a file (K236)
        put(fd, image, 5 * CS + j, b'w')
    return fd, image


def put(fd, image, off, data):
    assert os.pwrite(fd, data, off) == len(data)
    image.extend(bytes(max(0, off + len(data) - len(image))))
    image[off:off + len(data)] = data


def peer(path, image, off, data):
    fd = os.open(path, os.O_RDWR)
    try:
        put(fd, image, off, data)
        os.fsync(fd)
    finally:
        os.close(fd)


def one_round(case, i, a, b):
    name = '%s-%d' % (case, i)
    fd, image = create(a, name, case, i)
    ino = os.fstat(fd).st_ino
    mark = len(a.text())
    first = pay(case, i, 'one', CS - 16 if case == 'split' else H)
    second = pay(case, i, 'two', H)
    want = {}  # trace key -> the count that proves the case: at least one, or None for exactly none
    put(fd, image, 0, first)
    if case == 'halves':
        put(fd, image, H, second)
        want = {'lazy-store': 1, 'lazy-settle': 1, 'base-skip': 1}
    elif case == 'split':
        want = {'lazy-store': 1, 'lazy-settle': 1, 'base-skip': 1}  # the last 16 bytes follow below
    elif case in ('gapread', 'mmap'):
        if case == 'gapread':
            got = os.pread(fd, SPAN, H + SPAN)
        else:
            with mmap.mmap(fd, CS, prot=mmap.PROT_READ) as m:
                got = m[H + SPAN:H + 2 * SPAN]
        assert got == bytes(image[H + SPAN:H + 2 * SPAN]), '%s round %d: the gap read wrong bytes' % (case, i)
        put(fd, image, H, second)
        want = {'lazy-store': 1, 'lazy-settle': 1}
    elif case == 'never':
        want = {'lazy-store': 1, 'lazy-settle': 0}
    elif case == 'fsync':
        os.fsync(fd)
        put(fd, image, H, second)
        want = {'lazy-store': 1, 'base-skip': 0}
    elif case == 'peer':
        fb = os.open(b.path / name, os.O_RDWR)
        try:
            assert os.pread(fb, CS, 0) == bytes(image[:CS]), 'peer round %d: B read wrong bytes' % i
            put(fb, image, H - SPAN, pay(case, i, 'peer', 2 * SPAN))
            os.fsync(fb)
        finally:
            os.close(fb)
        put(fd, image, H, second)
        want = {'lazy-store': 1}
    elif case == 'unlink':
        os.unlink(a.path / name)
        assert os.pread(fd, SPAN, H + SPAN) == bytes(image[H + SPAN:H + 2 * SPAN]), 'unlink round %d: gap' % i
        os.fsync(fd)
        os.close(fd)
        return None, None, {}
    elif case == 'truncate':
        os.ftruncate(fd, H + 1)
        image[:] = image[:H + 1]
        put(fd, image, H, second)
        want = {'lazy-store': 1}
    elif case == 'disjoint':
        for j in range(40):
            put(fd, image, H + 1000 + j * 200, bytes([65 + j % 26]))
        want = {'lazy-store': 1}
    if case == 'split':
        put(fd, image, CS - 16, pay(case, i, 'tail', 16))
    os.fsync(fd)
    os.close(fd)
    text = a.text()[mark:]
    for key, n in want.items():
        got = len(re.findall(r'ino=%d ci=0 %s' % (ino, key), text))
        assert (got == 0) if n == 0 else (got >= n), \
            '%s round %d: %d %s lines, want %s: the deferred path was not as the case needs' % (case, i, got, key, n or 'none')
    return name, bytes(image), {}


try:
    c.start(1, quota='4G')
    c.start(2, join=1, quota='4G')
    c.start(3, join=1, quota='4G')
    for n in (1, 2, 3):
        c.wait_log(n, r'raft-host: formed: 3 members')
    menv = dict(env, EFS_DCACHE_TRACE='1')
    a, b = (k.Mount(c, 1, m, env=menv) for m in ('a', 'b'))
    for case in CASES:
        for i in range(ROUNDS):
            name, want, _ = one_round(case, i, a, b)
            if name is None:
                continue
            fresh = k.Mount(c, 1, 'new-%s-%d' % (case, i), env=env)
            got = (fresh.path / name).read_bytes()
            fresh.close()
            fresh.log.close()
            if got != want:
                bad = next((j for j, (x, y) in enumerate(zip(got, want)) if x != y), min(len(got), len(want)))
                raise AssertionError('%s round %d: WRONG BYTES: size %d want %d, first difference at %d' %
                                     (case, i, len(got), len(want), bad))
        print('K274 %-8s %d rounds, deferred path as the case needs, every byte equal on a new mount' % (case, ROUNDS),
              flush=True)
    print('K274 lazy two mounts PASS')
finally:
    c.stop_all()
