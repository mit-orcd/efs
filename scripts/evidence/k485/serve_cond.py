#!/usr/bin/env python3
"""serve_cond.py MOUNT_A MOUNT_B NAME: what read() returns while this mount's whole write() is unreported (O_DIRECT).

own-cut: ftruncate() below or inside the part, extended again, must read zeros past the cut.
two-mount: a second mount's ftruncate() or 4 KiB write; what A reads must be what is stored (B, after A's fsync()).
old: 200 reads after a row with a delta (K485) or a row cut by ftruncate() (K482), 1, 2 and 4 chunks."""
import mmap, os, sys, threading, time

CS = 128 * 1024
A, B, NAME = sys.argv[1:4]


def buf(n, c=b'.'):
    m = mmap.mmap(-1, n)
    m.write(c * n)
    return m


def op(path):
    return os.open(path, os.O_RDWR | os.O_CREAT | (0 if os.environ.get('BUFFERED') else os.O_DIRECT), 0o644)


def read(fd, n=CS):
    r = buf(n)
    got = os.preadv(fd, [r], 0)
    return r[:got]


def runs(b):
    """'b*131072' style: the bytes of a read, run length encoded."""
    out, i = [], 0
    while i < len(b):
        j = i + 1
        while j < len(b) and b[j] == b[i]:
            j += 1
        out.append('%s*%d' % (chr(b[i]) if b[i] else '0', j - i))
        i = j
    return '+'.join(out[:6]) + ('...' if len(out) > 6 else '') or 'empty'


def base(fd):
    """a: stored whole, then a 4 KiB delta on the row, both reported."""
    os.pwrite(fd, buf(CS, b'a'), 0); os.fsync(fd)
    os.pwrite(fd, buf(4096, b'a'), 8192); os.fsync(fd)


def whole(fd, sync):
    os.pwrite(fd, buf(CS, b'n'), 0)
    if not sync:
        return None
    t = threading.Thread(target=os.fsync, args=(fd,)); t.start()
    return t


for sync in () if os.environ.get('HELD') else (0, 1):
    mode = 'fsync' if sync else 'dirty'
    for cut in (0, CS // 2):
        fd = op('%s/cut-%s-%d-%s' % (A, mode, cut, NAME))
        base(fd)
        t = whole(fd, sync)
        os.ftruncate(fd, cut); os.ftruncate(fd, CS)
        got = read(fd)
        want = b'n' * cut + b'\0' * (CS - cut)
        if t:
            t.join()
        os.fsync(fd)
        print('%s own-cut %s cut=%d ino=%d: %s read=%s later=%s' % (NAME, mode, cut, os.fstat(fd).st_ino, 'PASS' if got == want else 'FAIL',
                                                             runs(got), runs(read(fd))), flush=True)
        os.close(fd)
    for act in ('cut0', 'cuthalf', 'write4k'):
        p = 'two-%s-%s-%s' % (mode, act, NAME)
        fa = op(A + '/' + p)
        base(fa)
        fb = op(B + '/' + p)
        t = whole(fa, sync)
        if act == 'write4k':
            os.pwrite(fb, buf(4096, b'z'), 4096)
        else:
            os.ftruncate(fb, 0 if act == 'cut0' else CS // 2)
            os.ftruncate(fb, CS)
        os.fsync(fb)
        r1 = read(fa)
        if t:
            t.join()
        os.fsync(fa)
        r2 = read(fb)
        r3 = read(fa)
        print('%s two-mount %s %s ino=%d: %s A-before-fsync=%s B-after=%s A-after=%s' % (
            NAME, mode, act, os.fstat(fa).st_ino, 'PASS' if r3 == r2 else 'FAIL', runs(r1), runs(r2), runs(r3)), flush=True)
        os.close(fa); os.close(fb)


def held(act):
    """A's whole write is flushed and its REPORT held; B truncates or writes: does B wait, what does A read?"""
    h = '/tmp/k485hold'
    os.makedirs(h, exist_ok=True)
    p = 'held-%s-%s' % (act, NAME)
    fa = op(A + '/' + p); base(fa)
    late = os.environ.get('LATE')  # LATE=1: the second mount opens only after the write() returned
    fbs = [] if late else [op(B + '/' + p)]
    open(h + '/report', 'w').close()
    t = whole(fa, 1)
    for _ in range(500):
        if os.path.exists(h + '/report.in'):
            break
        time.sleep(0.01)
    reached = os.path.exists(h + '/report.in')
    def other():
        if late:
            fbs.append(op(B + '/' + p))
        fb = fbs[0]
        if act == 'write4k':
            os.pwrite(fb, buf(4096, b'z'), 4096)
        else:
            os.ftruncate(fb, 0 if act == 'cut0' else CS // 2); os.ftruncate(fb, CS)
        os.fsync(fb)
    def step(*w):
        print('%s held %s:' % (NAME, act), *w, flush=True)
    step('write() returned with its REPORT held=%s; second mount %s' % (reached, 'opens and acts' if late else 'acts'))
    u = threading.Thread(target=other); u.start(); u.join(3)
    waited = u.is_alive()
    step('second mount waited=%s; this mount reads' % waited)
    got = []
    v = threading.Thread(target=lambda: got.append(read(fa))); v.start(); v.join(3)
    step('read() while held: %s' % (runs(got[0]) if got else 'WAITS'))
    os.unlink(h + '/report')
    if os.path.exists(h + '/report.in'):
        os.unlink(h + '/report.in')
    t.join(); u.join(); v.join(); os.fsync(fa)
    step('read() issued while held returned', runs(got[0]))
    fb = fbs[0]
    r2 = read(fb); r3 = read(fa)
    step('ino=%d B-after=%s A-after=%s %s' % (os.fstat(fa).st_ino, runs(r2), runs(r3), 'PASS' if r2 == r3 else 'FAIL'))
    os.close(fa); os.close(fb)


def old(shape, n, how, tries=200, part=False):
    """how: delta (a 4 KiB report leaves a span) or cut0/cuthalf (the row is shorter than the chunk)."""
    fd = op('%s/old-%s%d-%s-%s' % (A, shape, n, how, NAME))
    bad = first = zeros = 0
    r = buf(n * CS)
    for i in range(tries):
        o, w = bytes([65 + i % 2 * 2]), bytes([66 + i % 2 * 2])
        os.pwrite(fd, buf(n * CS, o), 0); os.fsync(fd)
        if how == 'delta':
            for k in range(n):
                os.pwrite(fd, buf(4096, o), k * CS + 8192)
        else:
            os.ftruncate(fd, 0 if how == 'cut0' else n * CS - CS // 2)
        os.fsync(fd)
        if part:  # one 4 KiB write: the entry is not UNCOND
            os.pwrite(fd, buf(4096, w), 16384)
        else:
            os.pwrite(fd, buf(n * CS, w), 0)
        t = None
        if shape == 'fsync':
            t = threading.Thread(target=os.fsync, args=(fd,)); t.start()
        got = os.preadv(fd, [r], 0)
        miss = 4096 - r[16384:20480].count(w) if part else n * CS - r[:got].count(w)
        if miss:
            bad += 1; first = first or miss; zeros += r[:got].count(b'\0') > 0
        if t:
            t.join()
    os.close(fd)
    print('%s %s %s %d chunks %s: %d of %d reads wrong (first: %d bytes; with zeros: %d)' % (
        NAME, 'part' if part else 'old', shape, n, how, bad, tries, first, zeros), flush=True)


if os.environ.get('HELD'):
    held(os.environ['HELD'])
elif os.environ.get('CELLS'):
    pass
elif os.environ.get('PART'):
    for n in (1, 2, 4):
        for shape in ('dirty', 'fsync'):
            for how in ('delta', 'cuthalf'):
                old(shape, n, how, part=True)
else:
    for n in (1, 2, 4):
        for shape in ('dirty', 'fsync'):
            for how in ('delta', 'cut0', 'cuthalf'):
                old(shape, n, how)
