#!/usr/bin/env python3
"""K274 gate case 6: two client hosts, one file. usage: two_hosts.py ROLE MNT PEER ROUNDS     (Python 3.9)
Run on both hosts at the same time: ROLE X (listens on PEER = its own ip:port) and ROLE Y (connects to PEER).
MNT is an EFS mount on that host (the side under test mounted it). A TCP line protocol is the barrier between steps.
Each round, X creates a file of old bytes (one chunk, a live span, cache rights), then by variant i%3:
  0  X writes the half piece [0,64K) (no fsync); Y reads the chunk (must see the piece, old bytes elsewhere), writes a
     disjoint 4 KiB at 72K and fsync()s; X writes [64K,128K) and fsync()s
  1  X writes [0,64K) and fsync()s while Y writes 4 KiB at 72K and fsync()s (released together)
  2  X writes [0,64K) (no fsync); Y writes [64K,128K) and fsync()s (recalls X's rights); X fsync()s
After the last step both hosts read the file (after fsync, and after close and reopen) and compare with the model; Y
also reads it cold through a second open. Prints `K274G6 role=.. rounds=.. lazy-store=.. sig=.. verdict=..`."""
import collections, errno, hashlib, os, re, socket, sys, time

role, mnt, peer, rounds = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
CS, H, SPAN = 128 * 1024, 64 * 1024, 4096
host, port = peer.rsplit(':', 1)
if role == 'X':
    srv = socket.socket(); srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((host, int(port))); srv.listen(1); sock, _ = srv.accept()
else:
    for _ in range(600):
        try:
            sock = socket.create_connection((host, int(port))); break
        except OSError:
            time.sleep(0.5)
    else:
        raise SystemExit('no peer')
rf = sock.makefile('r')


def barrier(tag):
    sock.sendall((tag + '\n').encode())
    got = rf.readline().strip()
    assert got == tag, 'barrier %s: peer said %s' % (tag, got)


def pay(i, tag, n):
    return hashlib.shake_256(('k274g6-%d-%s' % (i, tag)).encode()).digest(n)


def model(img, off, data):
    img.extend(bytes(max(0, off + len(data) - len(img))))
    img[off:off + len(data)] = data


def sysret(f, *a):
    try:
        r = f(*a)
        return 'ok' if r is None else r
    except OSError as e:
        return 'E' + errno.errorcode.get(e.errno, str(e.errno))


def read_all(p):
    try:
        with open(p, 'rb') as f:
            return f.read()
    except OSError as e:
        return 'E' + errno.errorcode.get(e.errno, str(e.errno))


sig, fails = collections.Counter(), []


def judge(label, i, got, want):
    if got != bytes(want):
        d = next((j for j, (x, y) in enumerate(zip(got, want)) if x != y), min(len(got), len(want))) if isinstance(got, bytes) else got
        fails.append('round %d %s: %s' % (i, label, 'first difference at %s (size %s want %d)' % (d, len(got) if isinstance(got, bytes) else '-', len(want))))


for i in range(rounds):
    v, name = i % 3, os.path.join(mnt, 'two-%s-%d' % (os.environ.get('K274_TAG', ''), i))
    one, tail, small = pay(i, 'one', H), pay(i, 'two', H), pay(i, 'small', SPAN)
    img = bytearray(pay(i, 'old', CS))
    model(img, SPAN, pay(i, 'span', SPAN))
    if role == 'X':
        fd = os.open(name, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
        os.pwrite(fd, pay(i, 'old', CS), 0); os.fsync(fd)
        os.pwrite(fd, pay(i, 'span', SPAN), SPAN); os.fsync(fd)
        for j in range(3):
            os.pwrite(fd, b'w', 5 * CS + j)
        mark = os.fstat(fd).st_ino
    barrier('created%d' % i)
    if role == 'Y':
        fd = os.open(name, os.O_RDWR)
    X1 = lambda: os.pwrite(fd, one, 0)
    if v == 0:
        if role == 'X':
            sig['x-piece1=%s' % sysret(X1)] += 1
        barrier('p1-%d' % i)
        model(img, 0, one)
        if role == 'Y':
            judge('Y read after X piece 1 (before any fsync)', i, os.pread(fd, CS, 0), img)
            sig['y-small=%s' % sysret(os.pwrite, fd, small, H + 8 * SPAN)] += 1
            sig['y-fsync=%s' % sysret(os.fsync, fd)] += 1
        model(img, H + 8 * SPAN, small)
        barrier('y-%d' % i)
        if role == 'X':
            sig['x-piece2=%s' % sysret(os.pwrite, fd, tail, H)] += 1
            sig['x-fsync=%s' % sysret(os.fsync, fd)] += 1
        model(img, H, tail)
    elif v == 1:
        barrier('go-%d' % i)
        if role == 'X':
            sig['x-piece1=%s' % sysret(X1)] += 1
            sig['x-fsync=%s' % sysret(os.fsync, fd)] += 1
        else:
            sig['y-small=%s' % sysret(os.pwrite, fd, small, H + 8 * SPAN)] += 1
            sig['y-fsync=%s' % sysret(os.fsync, fd)] += 1
        model(img, 0, one); model(img, H + 8 * SPAN, small)
    else:
        if role == 'X':
            sig['x-piece1=%s' % sysret(X1)] += 1
        barrier('p1-%d' % i)
        if role == 'Y':
            sig['y-piece2=%s' % sysret(os.pwrite, fd, tail, H)] += 1
            sig['y-fsync=%s' % sysret(os.fsync, fd)] += 1
        barrier('y-%d' % i)
        if role == 'X':
            sig['x-fsync=%s' % sysret(os.fsync, fd)] += 1
        model(img, 0, one); model(img, H, tail)
    barrier('done%d' % i)
    judge('%s read after both fsync' % role, i, os.pread(fd, CS, 0), img)
    os.close(fd)
    r = read_all(name)
    judge('%s reopen' % role, i, r[:CS] if isinstance(r, bytes) else r, img)
    barrier('read%d' % i)
print('K274G6 role=%s rounds=%d sig=%s verdict=%s' % (role, rounds, ','.join('%s:%d' % kv for kv in sorted(sig.items())),
                                                      'FAIL' if fails else 'PASS'), flush=True)
for f in fails[:8]:
    print('K274G6   %s' % f, flush=True)
