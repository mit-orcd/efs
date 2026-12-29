#!/usr/bin/env python3
"""Known content for the wire run. Block i of TAG is shake_256("TAG-i"), 1 MiB, so any offset can be checked anywhere.

gen TAG MIB            the stream on stdout
sha TAG MIB            its sha256
reads PATH TAG MIB     random 128 KiB reads, then strided ones, compared with the content
busy PATH STOPFLAG     rewrite another file until STOPFLAG exists (the other mount's load)
stopwrite PATH TAG MIB CTL   write, SIGTERM member 2 at a quarter, start it again at a half, fsync"""
import hashlib, os, random, sys, time
MIB, K128 = 1 << 20, 128 << 10


def block(tag, i):
    return hashlib.shake_256(('%s-%d' % (tag, i)).encode()).digest(MIB)


def want(tag, off, n):
    out = b''
    while n:
        i, o = divmod(off, MIB)
        piece = block(tag, i)[o:o + n]
        out, off, n = out + piece, off + len(piece), n - len(piece)
    return out


def write_all(fd, data):
    view = memoryview(data)
    while view:
        view = view[os.write(fd, view):]


def flag(ctl, what, done):
    open(os.path.join(ctl, what), 'w').close()
    end = time.time() + 90
    while done not in os.listdir(ctl):
        assert time.time() < end, 'no %s within 90 s' % done
        time.sleep(0.1)


cmd, a = sys.argv[1], sys.argv[2:]
if cmd == 'gen':
    for i in range(int(a[1])):
        write_all(1, block(a[0], i))
elif cmd == 'sha':
    h = hashlib.sha256()
    for i in range(int(a[1])):
        h.update(block(a[0], i))
    print(h.hexdigest())
elif cmd == 'reads':
    path, tag, size = a[0], a[1], int(a[2]) * MIB
    fd = os.open(path, os.O_RDONLY)
    rng = random.Random(401)
    plans = {'random': [rng.randrange(0, size - K128) for _ in range(1500)],
             'strided-1MiB+4KiB': list(range(0, size - K128, MIB + 4096))[:1500],
             'strided-384KiB': list(range(0, size - K128, 3 * K128))[:1500]}
    bad = 0
    for name, offs in plans.items():
        t, n = time.time(), 0
        for off in offs:
            got = os.pread(fd, K128, off)
            if got != want(tag, off, K128):
                n += 1
                if n <= 5:
                    print('BAD %s offset %d got %d bytes' % (name, off, len(got)))
        bad += n
        print('reads %s: %d reads, %d differ, %.1f s' % (name, len(offs), n, time.time() - t))
    sys.exit(1 if bad else 0)
elif cmd == 'busy':
    n, data = 0, block('busy', 0)
    while os.path.basename(a[1]) not in os.listdir(os.path.dirname(a[1])):
        fd = os.open(a[0], os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
        for _ in range(64):
            write_all(fd, data)
        os.close(fd)
        n += 64
    print('busy writer: %d MiB written' % n)
elif cmd == 'stopwrite':
    path, tag, mib, ctl = a[0], a[1], int(a[2]), a[3]
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    t = time.time()
    for i in range(mib):
        if i == mib // 4:
            open(os.path.join(ctl, 'term2'), 'w').close()
            print('term2 asked at %d MiB %.1f s' % (i, time.time() - t), flush=True)
        if i == mib // 2:
            flag(ctl, 'term2', 'termed2')
            flag(ctl, 'up2', 'upped2')
            print('member 2 down, then started again at %d MiB %.1f s' % (i, time.time() - t), flush=True)
        write_all(fd, block(tag, i))
    os.fsync(fd)
    os.close(fd)
    print('stopwrite: %d MiB written and fsynced, %.1f s' % (mib, time.time() - t))
