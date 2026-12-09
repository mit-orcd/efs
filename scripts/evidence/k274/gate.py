#!/usr/bin/env python3
"""K274 independent gate: cases 1-5 of docs/status/2026-12/k274-gate-20261209.md on one tree (head or base).

usage: EFS_STORE_ROOT=/data1/efs/runs/RUN TMPDIR=/data1/efs/runs/RUN/tmp EFS_EVIDENCE_PORTS=LOW-HIGH \
       K274G_ROUNDS=100 gate.py TREE [CASE ...]
TREE is built with `make libfuse; make EFS_FAULTS=1 all test-bins tests/faults/efsd`. It runs on a Linux host with FUSE;
three loopback members on TCP, mounts A (writer, EFS_DCACHE_TRACE=1) and B (reader, never touches a file before its
checks). Every case prints one line `K274G case=.. rounds=.. lazy-store=.. sig=.. verdict=..`; `sig` is the distribution of
syscall results (return value or errno), so head and base can be compared line by line. Bytes are read on mount B after
fsync(), on the writer after close() and reopen, and (cold) on a new mount at the end of the case.
A round's verdict is FAIL if the bytes are none of the allowed images: the model of what the syscalls returned, plus,
when a flush failed, the image without the failed piece. Zeros where old bytes were, or a mix, are none of them.
Cases: efault efault-disjoint enospc append append-mixed threads mounts direct mmap down down-disjoint
"""
import collections
import ctypes
import errno
import mmap
import os
import re
import signal
import sys
import tempfile
import threading
import time
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402

k.EFSD, k.FUSE, k.MGMT = tree / 'tests/faults/efsd', tree / 'efs-fuse', tree / 'efs-mgmt'
CS, H, SPAN, PAGE = 128 * 1024, 64 * 1024, 4096, mmap.PAGESIZE
ROUNDS = int(os.environ.get('K274G_ROUNDS', '100'))
ALL = 'efault efault-disjoint enospc append append-mixed threads mounts direct mmap down down-disjoint'.split()
CASES = sys.argv[2:] or ALL
libc = ctypes.CDLL(None, use_errno=True)
libc.pwrite.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_longlong]
libc.pwrite.restype = ctypes.c_ssize_t
libc.mmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_longlong]
libc.mmap.restype = ctypes.c_void_p
libc.mprotect.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int]
env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
env.setdefault('EFS_TRANSPORT', 'tcp')
work = Path(tempfile.mkdtemp(prefix='efs-k274g-', dir=os.environ.get('TMPDIR')))
c = k.Cluster(work, 'c', [1, 2, 3], env)
c.quota = os.environ.get('K274G_QUOTA', '4G')


def pay(case, i, tag, n):
    return k.payload('%s-%d-%s' % (case, i, tag), n)


def put(fd, image, off, data):
    assert os.pwrite(fd, data, off) == len(data)
    model(image, off, data)


def model(image, off, data):
    image.extend(bytes(max(0, off + len(data) - len(image))))
    image[off:off + len(data)] = data


def create(m, name, case, i, size=CS, span=True):
    """A file of one chunk of old bytes, a live span in it, and cache rights for this mount (third use, K236)."""
    fd = os.open(m.path / name, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
    old = pay(case, i, 'old', size)
    assert os.pwrite(fd, old, 0) == size
    os.fsync(fd)
    image = bytearray(old)
    if span and size == CS:
        s = pay(case, i, 'span', SPAN)
        put(fd, image, SPAN, s)
        os.fsync(fd)
    for j in range(3):
        put(fd, image, 5 * CS + j, b'w')
    return fd, image


def pwrite_fault(fd, data, off, good):
    """pwrite() of len(data) bytes from a buffer whose bytes from `good` (a page multiple) on are unmapped.
    Returns (n, 0) or (-1, errno)."""
    n = len(data)
    total = (n + PAGE - 1) // PAGE * PAGE
    addr = libc.mmap(None, total, 3, 0x22, -1, 0)  # PROT_READ|WRITE, MAP_PRIVATE|MAP_ANONYMOUS
    ctypes.memmove(addr, data, n)
    if good < total:
        assert libc.mprotect(addr + good, total - good, 0) == 0
    r = libc.pwrite(fd, addr, n, off)
    e = ctypes.get_errno() if r < 0 else 0
    libc.mprotect(addr, total, 3)
    return r, e


def pretty(r):
    return errno.errorcode.get(r[1], r[1]) if r[0] < 0 else str(r[0])


def sysret(f, *a):
    try:
        r = f(*a)
        return 'ok' if r is None else r
    except OSError as e:
        return 'E' + errno.errorcode.get(e.errno, str(e.errno))


def read_all(path):
    try:
        with open(path, 'rb') as f:
            return f.read()
    except OSError as e:
        return 'E' + errno.errorcode.get(e.errno, str(e.errno))


class Ctx:
    def __init__(self):
        self.a = self.b = None
        self.sig = collections.Counter()
        self.lazy = 0
        self.cold = []   # (name, allowed images) for the final read on a new mount
        self.fails = []
        self.notes = []

    def judge(self, label, name, got, allowed):
        if not isinstance(got, bytes) or got not in allowed:
            n = got if not isinstance(got, bytes) else (
                'size %d, first difference from the nearest allowed image at %d' % (len(got), min(
                    (next((j for j, (x, y) in enumerate(zip(got, w)) if x != y), min(len(got), len(w)))
                     for w in allowed))))
            self.fails.append('%s %s: %s' % (name, label, n))
            return False
        return True


SEQ = iter(range(1, 10 ** 6))


def mounts():
    n = next(SEQ)
    menv = dict(env, EFS_DCACHE_TRACE='1')
    return k.Mount(c, 1, 'a%d' % n, env=menv), k.Mount(c, 1, 'b%d' % n, env=env)


def finish(ctx, case, rounds, extra='', need_lazy=True):
    if ctx.cold:
        fresh = k.Mount(c, 1, 'cold-%s' % case, env=env)
        try:
            for name, allowed in ctx.cold:
                ctx.judge('cold mount', name, read_all(fresh.path / name), allowed)
        finally:
            fresh.close()
            fresh.log.close()
    sig = ','.join('%s:%d' % kv for kv in sorted(ctx.sig.items(), key=str))
    verdict = 'FAIL' if ctx.fails else 'PASS'
    if verdict == 'PASS' and need_lazy and not ctx.lazy:
        # bytes were right, but no entry was stored without its base: the case did not test the change
        verdict = 'NOTRUN(bytes right, no lazy-store line: the changed path was not reached)'
    print('K274G case=%s rounds=%d lazy-store=%d sig=%s%s verdict=%s' % (case, rounds, ctx.lazy, sig, extra, verdict),
          flush=True)
    for f in ctx.fails[:5]:
        print('K274G   %s: %s' % (case, f), flush=True)
    for n in ctx.notes[:5]:
        print('K274G   %s note: %s' % (case, n), flush=True)
    return verdict


def lazy_count(a, ino, mark):
    return len(re.findall(r'ino=%d ci=0 lazy-store' % ino, a.text()[mark:]))


def check(ctx, a, b, name, fd, allowed, ok_rc=None):
    """After fsync(): read on B; after close() and reopen: read on A; both must be an allowed image."""
    ctx.judge('B after fsync', name, read_all(b.path / name), allowed)
    os.close(fd)
    ctx.judge('A after reopen', name, read_all(a.path / name), allowed)
    ctx.cold.append((name, allowed))


def run_pieces(case, shape):
    """efault / efault-disjoint / enospc: first piece stored (lazy), second piece fails."""
    ctx = Ctx()
    a, b = mounts()
    ctx.a = a
    try:
        for i in range(ROUNDS):
            name = '%s-%d' % (case, i)
            fd, image = create(a, name, case, i)
            ino, mark = os.fstat(fd).st_ino, len(a.text())
            first = pay(case, i, 'one', H)
            put(fd, image, 0, first)
            allowed = shape(ctx, a, b, fd, image, i, name)
            ctx.lazy += lazy_count(a, ino, mark)
            check(ctx, a, b, name, fd, allowed)
    finally:
        b.close(); b.log.close(); a.close(); a.log.close()
    return finish(ctx, case, ROUNDS)


def shape_efault(disjoint):
    """Second piece of 64 KiB (adjacent: bytes H.., or disjoint: H+8K..), `good` bytes mapped, the rest not.
    good=0: EFAULT with nothing written; good=16 KiB: a short write (the mapped prefix)."""
    def f(ctx, a, b, fd, image, i, name):
        off = H + 8 * SPAN if disjoint else H
        good = (0, 4 * SPAN)[i % 2]
        second = pay('efault', i, 'two', H)
        r = pwrite_fault(fd, second, off, good)
        ctx.sig['pwrite#%d=%s' % (good // SPAN, pretty(r))] += 1
        if r[0] > 0:
            model(image, off, second[:r[0]])
        if r[0] < 0:
            assert r[1] == errno.EFAULT, 'pwrite with an unmapped buffer failed with %s' % pretty(r)
        got = os.pread(fd, CS, 0)   # the writer's own view
        ctx.judge('writer view after failed piece', name, got, [bytes(image[:CS])])
        ctx.sig['fsync=%s' % sysret(os.fsync, fd)] += 1
        return [bytes(image)]
    return f


def case_enospc():
    # the stores are small so that the fill is quick; each round fills, writes, fsync()s and frees
    ctx = Ctx()
    a, b = mounts()
    try:
        for i in range(int(os.environ.get('K274G_ENOSPC_ROUNDS', '1'))):
            name = 'enospc-%d' % i
            fd, image = create(a, name, 'enospc', i)
            ino, mark = os.fstat(fd).st_ino, len(a.text())
            # K284: what the members hold before any piece: chunk 0 as created, and with or without the 3 bytes at
            # chunk 5 (published or still cached only, which decides the size a reader sees)
            stored = [bytes(image), bytes(image[:CS])]
            first_only = bytearray(image)
            first = pay('enospc', i, 'one', H)
            put(fd, image, 0, first)
            first_only[:] = image
            second = pay('enospc', i, 'two', H)
            filler = os.open(b.path / ('filler-%d' % i), os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
            full = False
            try:
                for j in range(8192):
                    try:
                        os.pwrite(filler, b'\xa5' * (1 << 20), j << 20)
                        os.fsync(filler)
                    except OSError as e:
                        if e.errno != errno.ENOSPC:
                            raise
                        full = True
                        break
                ctx.sig['filled=%s' % full] += 1
                r = sysret(os.pwrite, fd, second, H)
                ctx.sig['pwrite=%s' % ('ok' if r == H else r)] += 1
                want_new = bytearray(first_only)
                if r == H:
                    want_new[H:H + H] = second
                rc = sysret(os.fsync, fd)
                ctx.sig['fsync=%s' % rc] += 1
                # while full: the chunk is old, old+first, or old+first+second; whole-chunk granularity at the members
                allowed = [bytes(first_only), bytes(want_new), bytes(image)] + stored
                got = read_all(b.path / name)
                ctx.judge('B while full (rc=%s)' % rc, name, got, allowed + [bytes(image)[:0] or bytes(image)])
            finally:
                sysret(os.close, filler)    # close() may report the ENOSPC of an earlier write
                sysret(os.unlink, b.path / ('filler-%d' % i))
            rc = sysret(os.fsync, fd)           # room again: the held chunk goes out
            ctx.sig['fsync-after-room=%s' % rc] += 1
            ctx.lazy += lazy_count(a, ino, mark)
            final = bytes(want_new)
            ctx.judge('B after room', name, read_all(b.path / name), [final, bytes(image)] + stored)
            ctx.sig['close=%s' % sysret(os.close, fd)] += 1
            ctx.judge('A reopen after room', name, read_all(a.path / name), [final, bytes(image)])
            ctx.cold.append((name, [final, bytes(image)] + stored))
    finally:
        b.close(); b.log.close(); a.close(); a.log.close()
    return finish(ctx, 'enospc', int(os.environ.get('K274G_ENOSPC_ROUNDS', '1')))


def case_append():
    """O_APPEND: the file is 64 KiB (chunk 0 has a row of 64 KiB); the first append is 64 KiB (reaches the chunk
    end, half a chunk: the shape the head stores without a base), the second goes to the next chunk. Variant mixed:
    a half-chunk pwrite at 0 on an O_RDWR fd, then the same fd gets O_APPEND (fcntl) and appends 32 KiB into the
    same chunk."""
    ctx = Ctx()
    a, b = mounts()
    try:
        for i in range(ROUNDS):
            name = 'append-%d' % i
            fd = os.open(a.path / name, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
            old = pay('append', i, 'old', H)
            image = bytearray(old)
            assert os.pwrite(fd, old, 0) == H
            os.fsync(fd)
            for j in range(3):
                put(fd, image, 5 * CS + j, b'w')
            os.ftruncate(fd, H)
            image[:] = image[:H]
            os.fsync(fd)
            os.close(fd)
            fd = os.open(a.path / name, os.O_RDWR | os.O_APPEND)
            for j in range(3):
                os.pread(fd, 1, 0)
            ino, mark = os.fstat(fd).st_ino, len(a.text())
            one, two = pay('append', i, 'one', H), pay('append', i, 'two', H)
            ctx.sig['append1=%s' % sysret(os.write, fd, one)] += 1
            image += one
            ctx.sig['append2=%s' % sysret(os.write, fd, two)] += 1
            image += two
            ctx.sig['fsync=%s' % sysret(os.fsync, fd)] += 1
            ctx.lazy += lazy_count(a, ino, mark)
            check(ctx, a, b, name, fd, [bytes(image)])
    finally:
        b.close(); b.log.close(); a.close(); a.log.close()
    return finish(ctx, 'append', ROUNDS, extra=' control(append stage, never lazy)', need_lazy=False)


def case_append_mixed():
    """The file is 112 KiB (chunk 0 holds 112 KiB of old bytes). A pwrite of a half chunk (even rounds: 64 KiB at 0,
    leaving 48 KiB of old bytes between it and EOF) or of the whole file (odd rounds: 112 KiB at 0), then the same fd
    gets O_APPEND (fcntl) and appends 16 KiB at EOF, into the same chunk: a disjoint piece (even) or one that
    completes the chunk (odd)."""
    import fcntl
    SZ, T = 7 * 16 * 1024, 4 * CS   # the file is four chunks and 112 KiB: chunk 4 is the one under test
    ctx = Ctx()
    a, b = mounts()
    try:
        for i in range(ROUNDS):
            name = 'append-mixed-%d' % i
            # B builds the file (chunk 4 whole, a span, cut to 112 KiB); A has never read chunk 4, so its first piece
            # meets a row with a generation and no cached body, as the shape of the head needs
            fb, image = create(b, name, 'am', i, size=T + CS, span=False)
            put(fb, image, T + SPAN, pay('am', i, 'span', SPAN))
            os.ftruncate(fb, T + SZ)
            image[:] = image[:T + SZ]
            os.fsync(fb)
            os.close(fb)
            fd = k.cached(os.open(a.path / name, os.O_RDWR))
            ino, mark = os.fstat(fd).st_ino, len(a.text())
            put(fd, image, T, pay('am', i, 'one', H if i % 2 == 0 else SZ))
            fcntl.fcntl(fd, fcntl.F_SETFL, fcntl.fcntl(fd, fcntl.F_GETFL) | os.O_APPEND)
            ap = pay('am', i, 'app', CS - SZ)
            ctx.sig['append=%s' % sysret(os.write, fd, ap)] += 1
            image += ap
            ctx.sig['fsync=%s' % sysret(os.fsync, fd)] += 1
            ctx.lazy += len(re.findall(r'ino=%d ci=4 lazy-store' % ino, a.text()[mark:]))
            check(ctx, a, b, name, fd, [bytes(image)])
    finally:
        b.close(); b.log.close(); a.close(); a.log.close()
    return finish(ctx, 'append-mixed', ROUNDS)


def writer(m, name, off, data, bar, out, key):
    fd = os.open(m.path / name, os.O_RDWR)
    try:
        bar.wait()
        out[key] = sysret(os.pwrite, fd, data, off)
        out[key + '-fsync'] = sysret(os.fsync, fd)
    finally:
        os.close(fd)


def case_concurrent(case, two_mounts):
    """One thread writes the half piece [0,H); another a disjoint range [H+8K,H+12K) (variant i%2==1: the adjacent
    range [H,CS)); both fsync(). Threads on one mount, or one thread on each of two mounts."""
    ctx = Ctx()
    a, b = mounts()
    a2 = k.Mount(c, 1, 'a2-%d' % next(SEQ), env=dict(env, EFS_DCACHE_TRACE='1')) if two_mounts else a
    rd = k.Mount(c, 1, 'r%d' % next(SEQ), env=env)
    try:
        for i in range(ROUNDS):
            name = '%s-%d' % (case, i)
            fd, image = create(a, name, case, i)
            os.fsync(fd)
            os.close(fd)
            ino, mark = os.stat(a.path / name).st_ino, len(a.text())
            one = pay(case, i, 'one', H)
            off2, n2 = (H, CS - H) if i % 2 else (H + 8 * SPAN, 4 * SPAN)
            two = pay(case, i, 'two', n2)
            bar, out = threading.Barrier(2), {}
            ts = [threading.Thread(target=writer, args=(a, name, 0, one, bar, out, 'w1')),
                  threading.Thread(target=writer, args=(a2, name, off2, two, bar, out, 'w2'))]
            [t.start() for t in ts]
            [t.join() for t in ts]
            for key in ('w1', 'w2', 'w1-fsync', 'w2-fsync'):
                ctx.sig['%s=%s' % (key, out[key] if isinstance(out[key], str) else 'ok')] += 1
            model(image, 0, one)
            model(image, off2, two)
            ctx.lazy += lazy_count(a, ino, mark)
            allowed = [bytes(image)]
            ctx.judge('reader mount after both fsync', name, read_all(rd.path / name), allowed)
            ctx.judge('writer mount A reopen', name, read_all(a.path / name), allowed)
            ctx.cold.append((name, allowed))
    finally:
        rd.close(); rd.log.close()
        if two_mounts:
            a2.close(); a2.log.close()
        b.close(); b.log.close(); a.close(); a.log.close()
    return finish(ctx, case, ROUNDS)


def aligned(n):
    m = mmap.mmap(-1, max(n, PAGE))
    return m


def case_direct():
    """O_DIRECT (aligned buffers) over a chunk whose first half is stored by a buffered fd: (a) both pieces direct,
    (b) buffered half then direct second half, (c) buffered half then a direct read of the whole chunk before any
    fsync(), (d) direct half then buffered second half, (e) buffered half, direct 4 KiB disjoint piece."""
    ctx = Ctx()
    a, b = mounts()
    try:
        probe = os.open(a.path / 'direct-probe', os.O_RDWR | os.O_CREAT | os.O_DIRECT, 0o600)
        os.close(probe)
    except OSError as e:
        b.close(); b.log.close(); a.close(); a.log.close()
        print('K274G case=direct NOTRUN open(O_DIRECT) on the mount fails with %s' % errno.errorcode.get(e.errno), flush=True)
        return 'NOTRUN'
    try:
        for i in range(ROUNDS):
            sub = 'abcde'[i % 5]
            name = 'direct-%s-%d' % (sub, i)
            fd, image = create(a, name, 'direct' + sub, i)
            ino, mark = os.fstat(fd).st_ino, len(a.text())
            fdd = os.open(a.path / name, os.O_RDWR | os.O_DIRECT)
            one, two = pay('direct', i, 'one', H), pay('direct', i, 'two', H)
            bone, btwo = aligned(H), aligned(H)
            bone[:H], btwo[:H] = one, two
            if sub == 'a':
                ctx.sig['a:d1=%s' % sysret(os.pwrite, fdd, bone, 0)] += 1
                model(image, 0, one)
                ctx.sig['a:d2=%s' % sysret(os.pwrite, fdd, btwo, H)] += 1
                model(image, H, two)
            elif sub == 'b':
                put(fd, image, 0, one)
                ctx.sig['b:d2=%s' % sysret(os.pwrite, fdd, btwo, H)] += 1
                model(image, H, two)
            elif sub == 'c':
                put(fd, image, 0, one)
                rb = aligned(CS)
                n = os.preadv(fdd, [rb], 0)
                ctx.sig['c:dread=%s' % n] += 1
                ctx.judge('direct read before fsync', name, bytes(rb[:n]), [bytes(image[:CS])])
                put(fd, image, H, two)
            elif sub == 'd':
                ctx.sig['d:d1=%s' % sysret(os.pwrite, fdd, bone, 0)] += 1
                model(image, 0, one)
                put(fd, image, H, two)
            else:
                put(fd, image, 0, one)
                small = aligned(SPAN)
                small[:SPAN] = pay('direct', i, 'small', SPAN)
                ctx.sig['e:d3=%s' % sysret(os.pwrite, fdd, small, H + 8 * SPAN)] += 1
                model(image, H + 8 * SPAN, bytes(small[:SPAN]))
            ctx.sig['%s:fsync=%s/%s' % (sub, sysret(os.fsync, fd), sysret(os.fsync, fdd))] += 1
            ctx.lazy += lazy_count(a, ino, mark)
            os.close(fdd)
            check(ctx, a, b, name, fd, [bytes(image)])
    finally:
        b.close(); b.log.close(); a.close(); a.log.close()
    return finish(ctx, 'direct', ROUNDS)


def case_mmap():
    """mmap() with msync() on the file: the design page says the mount refuses it with ENODEV. Tried here in every
    form; if no mapping can be made the case is NOTRUN, with the errno of each form."""
    a, b = mounts()
    try:
        fd, image = create(a, 'mmap-probe', 'mmap', 0)
        put(fd, image, 0, pay('mmap', 0, 'one', H))
        forms = {}
        for label, prot, flags in (('shared-rw', mmap.PROT_READ | mmap.PROT_WRITE, mmap.MAP_SHARED),
                                   ('shared-r', mmap.PROT_READ, mmap.MAP_SHARED),
                                   ('private-r', mmap.PROT_READ, mmap.MAP_PRIVATE),
                                   ('private-rw', mmap.PROT_READ | mmap.PROT_WRITE, mmap.MAP_PRIVATE)):
            try:
                m = mmap.mmap(fd, CS, flags, prot)
                forms[label] = 'OK'
                m.close()
            except OSError as e:
                forms[label] = errno.errorcode.get(e.errno, str(e.errno))
        os.close(fd)
    finally:
        b.close(); b.log.close(); a.close(); a.log.close()
    ctx = Ctx()
    a, b = mounts()
    try:
        for i in range(max(5, ROUNDS // 5)):
            name = 'mmap-%d' % i
            fd, image = create(a, name, 'mmap', i)
            ino, mark = os.fstat(fd).st_ino, len(a.text())
            put(fd, image, 0, pay('mmap', i, 'one', H))
            m = mmap.mmap(fd, CS, mmap.MAP_PRIVATE, mmap.PROT_READ)   # a reader of the gap, before any fsync
            ctx.judge('private mapping after piece 1', name, bytes(m[:CS]), [bytes(image[:CS])])
            m.close()
            put(fd, image, H, pay('mmap', i, 'two', H))
            ctx.sig['fsync=%s' % sysret(os.fsync, fd)] += 1
            m = mmap.mmap(fd, CS, mmap.MAP_PRIVATE, mmap.PROT_READ)
            ctx.judge('private mapping after fsync', name, bytes(m[:CS]), [bytes(image[:CS])])
            m.close()
            ctx.lazy += lazy_count(a, ino, mark)
            check(ctx, a, b, name, fd, [bytes(image)])
    finally:
        b.close(); b.log.close(); a.close(); a.log.close()
    print('K274G case=mmap-msync NOTRUN mmap(MAP_SHARED) fails on the mount: %s; msync() cannot be reached. '
          'MAP_PRIVATE read mappings tested below' % forms, flush=True)
    return finish(ctx, 'mmap-private-read', max(5, ROUNDS // 5))


def case_down(disjoint):
    """3 members; the first piece is stored (lazy), member 3 or 2 is stopped by pid, the second piece is written
    (adjacent half, or disjoint 4 KiB), then fsync(). The result is recorded, then the member is restarted. Allowed
    at every read: the file with both pieces, or with neither the second piece nor (the flush failed) any new byte."""
    case = 'down-disjoint' if disjoint else 'down'
    ctx = Ctx()
    a, b = mounts()
    rounds = max(4, ROUNDS // 20)
    try:
        for i in range(rounds):
            name = '%s-%d' % (case, i)
            victim = 3 if i % 2 == 0 else 2
            fd, image = create(a, name, case, i)
            ino, mark = os.fstat(fd).st_ino, len(a.text())
            old_img = bytes(image)
            first = pay(case, i, 'one', H)
            put(fd, image, 0, first)
            first_img = bytes(image)
            c.stop(victim)
            off, data = (H + 8 * SPAN, pay(case, i, 'two', SPAN)) if disjoint else (H, pay(case, i, 'two', H))
            r = sysret(os.pwrite, fd, data, off)
            ctx.sig['pwrite(victim down)=%s' % ('ok' if r == len(data) else r)] += 1
            if r == len(data):
                model(image, off, data)
            rc = sysret(os.fsync, fd)
            ctx.sig['fsync=%s' % rc] += 1
            full = bytes(image)
            allowed = [full] if rc == 0 else [full, first_img, old_img]
            ctx.judge('B after fsync (rc=%s, member %d down)' % (rc, victim), name, read_all(b.path / name), allowed)
            c.restart(victim, quota=c.quota)
            c.wait_voters([1, 2, 3], lambda n, s: True)
            rc2 = sysret(os.fsync, fd)
            ctx.sig['fsync-after-restart=%s' % rc2] += 1
            ctx.lazy += lazy_count(a, ino, mark)
            allowed2 = [full] if (rc == 0 or rc2 == 0) else [full, first_img, old_img]
            ctx.judge('B after member %d back' % victim, name, read_all(b.path / name), allowed2)
            os.close(fd)
            ctx.judge('A reopen', name, read_all(a.path / name), allowed2)
            ctx.cold.append((name, allowed2))
    finally:
        b.close(); b.log.close(); a.close(); a.log.close()
    return finish(ctx, case, rounds)


try:
    c.start(1, quota=c.quota)
    c.start(2, join=1, quota=c.quota)
    c.start(3, join=1, quota=c.quota)
    for n in (1, 2, 3):
        c.wait_log(n, r'raft-host: formed: 3 members')
    results = {}
    for case in CASES:
        if case == 'efault':
            results[case] = run_pieces(case, shape_efault(False))
        elif case == 'efault-disjoint':
            results[case] = run_pieces(case, shape_efault(True))
        elif case == 'enospc':
            results[case] = case_enospc()
        elif case == 'append':
            results[case] = case_append()
        elif case == 'append-mixed':
            results[case] = case_append_mixed()
        elif case == 'threads':
            results[case] = case_concurrent('threads', False)
        elif case == 'mounts':
            results[case] = case_concurrent('mounts', True)
        elif case == 'direct':
            results[case] = case_direct()
        elif case == 'mmap':
            results[case] = case_mmap()
        elif case == 'down':
            results[case] = case_down(False)
        elif case == 'down-disjoint':
            results[case] = case_down(True)
        else:
            raise SystemExit('unknown case %s' % case)
    print('K274G summary %s' % ' '.join('%s=%s' % kv for kv in results.items()), flush=True)
finally:
    c.stop_all()
