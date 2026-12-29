#!/usr/bin/env python3
"""Known content for the wire run. Block i of TAG is shake_256("TAG-i"), 1 MiB, so any offset can be checked anywhere.

gen TAG MIB            the stream on stdout
sha TAG MIB            its sha256
reads PATH TAG MIB     random 128 KiB reads, then strided ones, compared with the content
busy PATH STOPFLAG     rewrite another file until STOPFLAG exists (the other mount's load)
stopwrite PATH TAG MIB CTL   write, SIGTERM member 2 at a quarter, start it again at a half, fsync
stride PATH TAG MIB    128 KiB every 1 MiB + 4 KiB, compared (the read-ahead path cell)
K602: names DIR N (the kept names); churn DIR STOPFLAG (others created and removed); list DIR N PASSES
K121: twrite PATH CTL (mount A); tshrink PATH CTL (mount B); tcheck PATH CTL (either mount)"""
import collections, hashlib, json, os, random, sys, time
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


def seen(ctl, name):
    return name in os.listdir(ctl)  # a listing: NFS may cache a name's absence


def mark(ctl, name, text=''):
    tmp = os.path.join(ctl, '.tmp-' + name)
    with open(tmp, 'w') as f:
        f.write(text)
    os.rename(tmp, os.path.join(ctl, name))


def wait(ctl, name, secs=120):
    end = time.time() + secs
    while not seen(ctl, name):
        assert time.time() < end and not seen(ctl, 'tr-stop'), 'no %s within %d s, or the cell was stopped' % (name, secs)
        time.sleep(0.05)


# K121 cell: CHUNKS chunks of 1 MiB; mount B cuts to CUT (inside a chunk) and grows back to the full size
CHUNKS, CUT, CYCLES = 64, 32 * MIB + 5000, 40


def tchunk(i, version):
    return block('t%d-%d' % (i, version), 0)


def texpect(rec):
    """rec: {'last': {chunk: version fsync'd before the last shrink}, 'final': {chunk: version fsync'd after it}}"""
    out = []
    for i in range(CHUNKS):
        if str(i) in rec['final']:
            out.append(tchunk(i, rec['final'][str(i)]))
            continue
        keep = max(0, min(MIB, CUT - i * MIB))  # bytes below the cut were never truncated
        old = tchunk(i, rec['last'][str(i)]) if str(i) in rec['last'] else bytes(MIB)
        out.append(old[:keep] + bytes(MIB - keep))
    return out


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
elif cmd == 'stride':
    path, tag, size = a[0], a[1], int(a[2]) * MIB
    fd = os.open(path, os.O_RDONLY)
    offs = range(0, size - K128, MIB + 4096)
    bad = sum(os.pread(fd, K128, off) != want(tag, off, K128) for off in offs)
    print('stride: %d reads of 128 KiB, %d differ' % (len(offs), bad))
    sys.exit(1 if bad else 0)
elif cmd == 'names':
    os.mkdir(a[0])
    for i in range(int(a[1])):
        os.close(os.open(os.path.join(a[0], 'keep-%05d' % i), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
    print('%s kept names created' % a[1])
elif cmd == 'churn':
    def other(n):
        return os.path.join(a[0], 'keep-%05d.x%07d' % (n * 613 % 10000, n))

    n = 0
    while not seen(os.path.dirname(a[1]), os.path.basename(a[1])):
        os.close(os.open(other(n), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
        if n >= 50:
            os.unlink(other(n - 50))
        n += 1
    print('churn: %d other names created, %d removed' % (n, max(0, n - 50)))
elif cmd == 'list':
    d, keep, bad, moved, before = a[0], {'keep-%05d' % i for i in range(int(a[1]))}, 0, 0, None
    for p in range(int(a[2])):
        names = os.listdir(d)
        count = collections.Counter(names)
        missing = len(keep - set(count))
        twice = sorted(n for n, c in count.items() if c > 1)
        others = set(count) - keep
        moved += before is not None and others != before
        before = others
        print('pass %d: %d names, kept %d, missing %d, listed twice %d %s' %
              (p, len(names), len(keep) - missing, missing, len(twice), twice[:3]))
        bad += bool(missing or twice or any('.x' not in n for n in others))
    assert moved, 'no pass saw the other names change: mount A was not writing during the listings'
    print('list: %d passes, %d bad, other names changed between %d' % (int(a[2]), bad, moved))
    sys.exit(1 if bad else 0)
elif cmd == 'twrite':
    path, ctl = a
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    os.ftruncate(fd, CHUNKS * MIB)
    os.fsync(fd)
    mark(ctl, 'tr-ready')
    rng, last, n = random.Random(121), {}, 0

    def put(i):
        global n
        n += 1
        view, off = memoryview(tchunk(i, n)), i * MIB
        while view:
            k = os.pwrite(fd, view, off)
            view, off = view[k:], off + k
        os.fsync(fd)  # any errno ends the cell
        return n

    while not (n % 4 == 0 and seen(ctl, 'tr-pause')):
        i = rng.randrange(CHUNKS)
        last[str(i)] = put(i)
        if n % 4 == 0:
            mark(ctl, 'tr-n%06d' % n)
        assert n < 20000 and not seen(ctl, 'tr-stop'), 'mount B never asked for the pause'
    mark(ctl, 'tr-paused')
    wait(ctl, 'tr-shrunk')
    final = {str(i): put(i) for i in range(0, CHUNKS, 3)}
    os.close(fd)
    mark(ctl, 'tr-expect', json.dumps({'last': last, 'final': final}))
    print('twrite: %d chunk writes each fsync()ed, %d of them after the last shrink' % (n, len(final)))
elif cmd == 'tshrink':
    path, ctl = a
    wait(ctl, 'tr-ready')
    fd = os.open(path, os.O_RDWR)

    def cycle():
        os.ftruncate(fd, CUT)
        os.ftruncate(fd, CHUNKS * MIB)

    for c in range(CYCLES):  # one shrink and grow per 4 chunk writes of mount A, so they interleave
        end = time.time() + 60
        while sum(f.startswith('tr-n') for f in os.listdir(ctl)) <= c:
            assert time.time() < end, 'mount A stopped writing'
            time.sleep(0.02)
        cycle()
    mark(ctl, 'tr-pause')
    wait(ctl, 'tr-paused')
    cycle()  # the last shrink: every earlier write of mount A has returned from fsync()
    os.fsync(fd)
    os.close(fd)
    mark(ctl, 'tr-shrunk')
    print('tshrink: %d shrink and grow cycles beside the writes, then the last one' % CYCLES)
elif cmd == 'tcheck':
    path, ctl = a
    wait(ctl, 'tr-expect')
    with open(os.path.join(ctl, 'tr-expect')) as f:
        rec = json.load(f)
    with open(path, 'rb') as f:
        got = f.read()
    bad = [i for i, w in enumerate(texpect(rec)) if got[i * MIB:(i + 1) * MIB] != w]
    for i in bad[:5]:
        g, w = got[i * MIB:(i + 1) * MIB], texpect(rec)[i]
        at = next((k for k in range(min(len(g), len(w))) if g[k] != w[k]), min(len(g), len(w)))
        print('BAD chunk %d (%s) first difference at byte %d' % (i, 'after the shrink' if str(i) in rec['final'] else 'before it', i * MIB + at))
    print('tcheck: size %d (want %d), %d of %d chunks differ' % (len(got), CHUNKS * MIB, len(bad), CHUNKS))
    sys.exit(1 if bad or len(got) != CHUNKS * MIB else 0)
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
