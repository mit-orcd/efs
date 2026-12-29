#!/usr/bin/env python3
"""K531: what write() returns on today's client once a ticket stream is full, with no fsync() on the file being timed.
Scratch build only: EFS_PUT_TICKET_MAX 128 (include/efs/put_ticket.h), then
make efsd efs-fuse efs-mgmt tests/faults/efsd; run from the tree root with EFS_STORE_ROOT and TMPDIR on the store volume. Three private members, one mount. Phases: (A) 1 MiB rewritten in place,
(B) 4 KiB partial writes into it, (C) 1 MiB rewritten in other files whose chunks share its lane shards. Every
pwrite() is timed on its own; fsync()/close() come after, to show whether the stream was stuck."""
import errno, mmap, os, random, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, 'tests')
import k33_daemons as k
from k33_daemons import Cluster, Mount

QUOTA = os.environ.get('K531_QUOTA', '2G')  # less, with shorter phases, on a volume short of room
SCALE = float(os.environ.get('K531_SCALE', '1'))
work = Path(tempfile.mkdtemp(prefix='efs-k531w-', dir=os.environ.get('TMPDIR')))
env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
c = Cluster(work, 'k531w', [1, 2, 3], env)
MiB, CHUNK = 1 << 20, 1 << 17


def shard(ino, lane):
    stride = 2 * ((ino * 2654435761 & 0xffffffff) & 0x7ff) + 1
    return ((ino & 0xfff) + lane * stride) & 0xfff


def call(fn, *a):
    t = time.monotonic()
    try:
        r, e = fn(*a), 'ok'
    except OSError as x:
        r, e = -1, errno.errorcode[x.errno]
    return r, e, time.monotonic() - t


def phase(name, seconds, one):
    n = short = 0
    worst, bad, start = 0.0, [], time.monotonic()
    while time.monotonic() - start < seconds * SCALE:
        fd, data, off = one()
        r, e, dt = call(os.pwrite, fd, data, off)
        n += 1
        worst = max(worst, dt)
        if e != 'ok':
            bad.append((e, round(dt, 3), round(time.monotonic() - start, 1)))
            if len(bad) >= 5:
                break
        elif r != len(data):
            short += 1
    print(f'{name}: {n} pwrite(), longest {worst:.3f} s, short or zero {short}, failed {len(bad)} {bad}', flush=True)


try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota=QUOTA)
    c.wait_members([1, 2, 3], 3)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    print(f'client {k.FUSE}', flush=True)
    m = Mount(c, 1, 'w')
    buf = mmap.mmap(-1, MiB)
    buf.write(os.urandom(MiB))
    f = os.open(m.path / 'f', os.O_RDWR | os.O_CREAT, 0o644)
    assert os.pwrite(f, buf, 0) == MiB
    os.fsync(f)
    ino = os.fstat(f).st_ino
    want = {shard(ino, i): i for i in range(8)}
    sib = []  # (fd, offset of a MiB whose first chunk shares a lane shard with a chunk of f)
    for i in range(16):
        fd = os.open(m.path / f's{i}', os.O_RDWR | os.O_CREAT, 0o644)
        s = os.fstat(fd).st_ino
        hit = next((l for l in range(0, 64, 8) if shard(s, l) in want), None)
        if hit is None:
            os.close(fd)
            continue
        os.pwrite(fd, buf, hit * CHUNK)
        os.fsync(fd)
        sib.append((fd, hit * CHUNK))
    print(f'siblings sharing a shard: {len(sib)}', flush=True)
    phase('A rewrite of 1 MiB', 60, lambda: (f, buf, 0))
    rnd = random.Random(1)
    phase('B 4 KiB into the same file', 45, lambda: (f, buf[:4096], rnd.randrange(MiB // 4096) * 4096))
    if sib:
        it = [0]
        def nxt():
            it[0] += 1
            fd, off = sib[it[0] % len(sib)]
            return fd, buf, off
        phase('C other files, shared shards', 60, nxt)
    for what, fn, fd in [('fsync(f)', os.fsync, f), ('close(f)', os.close, f)] + [('fsync(sibling)', os.fsync, sib[0][0])] * bool(sib) + [(f'close(sibling {n})', os.close, fd) for n, (fd, _) in enumerate(sib)]:
        _, e, dt = call(fn, fd)
        print(f'{what}: {e} after {dt:.3f} s', flush=True)
    text = m.text()
    for key in ('rc=-13', 'UNMOUNT DATA LOSS', 'write-pressure-exhausted', 'put-stream-full'):
        print(f'client log lines with "{key}": {sum(key in l for l in text.splitlines())}', flush=True)
    for l in [l for l in text.splitlines() if 'put-stream-full' in l][:2]:
        print(l, flush=True)
finally:
    c.stop_all()
