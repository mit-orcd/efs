#!/usr/bin/env python3
"""K474 rates: python3 rates.py TREE MODE...   (three members and the mounts on this host, stores under EFS_STORE_ROOT)

rand1 rand512 rand4k: one writer, pwrite() at random aligned offsets of a stored K474_MIB file for SECS, then fsync().
seq1m: whole-chunk 1 MiB pwrite()s over that file, again and again, for SECS. seqnew4k: 4 KiB appended into a new file.
many4k: 12 mounts x 8 writer processes, each mount's writers in one stored K474_MIB file, for SECS, then fsync().
Every mode uses fresh mounts. ops_s counts the write loop alone; fsync_s is the fsync() after it (many4k: the slowest writer's)."""
import multiprocessing, os, random, sys, tempfile, time
from pathlib import Path
tree = Path(sys.argv[1]).resolve(); sys.path.insert(0, str(tree / 'tests')); os.chdir(tree)
import k33_daemons
from k33_daemons import Cluster, Mount, payload
k33_daemons.EFSD = tree / 'efsd'  # the plain daemon, not the fault build the tests use

SECS, MB = 20, 1 << 20
SIZE = int(os.environ.get('K474_MIB', '64')) * MB
NEW = int(os.environ.get('K474_NEW_MIB', '1024')) * MB  # seqnew4k: 262,144 writes
RAND = {'rand1': 1, 'rand512': 512, 'rand4k': 4096}


def stored(c, k, name):
    a = Mount(c, 1, f'a{k}-{name}')
    with open(a.path / name, 'wb') as f:
        for _ in range(SIZE // MB):
            f.write(payload(name, MB))
        f.flush()
        os.fsync(f.fileno())
    a.close()


def writer(path, bs, seed, out):
    fd = os.open(path, os.O_WRONLY)
    r, buf, n = random.Random(seed), b'r' * bs, 0
    end = time.monotonic() + SECS
    while time.monotonic() < end:
        assert os.pwrite(fd, buf, r.randrange(SIZE // bs) * bs) == bs
        n += 1
    t0 = time.monotonic()
    os.fsync(fd)
    out.put((n, time.monotonic() - t0))
    os.close(fd)


def one(c, k, mode):
    name, new = f'f{k}', mode == 'seqnew4k'
    bs = RAND.get(mode, MB if mode == 'seq1m' else 4096)
    if not new:
        stored(c, k, name)
    b = Mount(c, 1, f'b{k}')
    fd = os.open(b.path / name, os.O_WRONLY | (os.O_CREAT if new else 0), 0o644)
    buf, r, n = b'r' * bs, random.Random(474), 0
    t0 = time.monotonic()
    while time.monotonic() - t0 < SECS and (not new or n * bs < NEW):
        off = r.randrange(SIZE // bs) * bs if mode in RAND else (n * bs if new else n * bs % SIZE)
        assert os.pwrite(fd, buf, off) == bs
        n += 1
    t = time.monotonic() - t0
    os.fsync(fd)
    fs = time.monotonic() - t0 - t
    os.close(fd)
    b.close()
    return n, bs, t, fs


def many(c, k, bs=4096, mounts=12, writers=8):
    names = [f'm{k}-{m}' for m in range(mounts)]
    for name in names:
        stored(c, k, name)
    ms = [Mount(c, 1 + m % 3, f'w{k}-{m}') for m in range(mounts)]
    ctx = multiprocessing.get_context('fork')
    out = ctx.Queue()
    ps = [ctx.Process(target=writer, args=(str(ms[m].path / names[m]), bs, 100 * m + w, out))
          for m in range(mounts) for w in range(writers)]
    for p in ps:
        p.start()
    got = [out.get(timeout=300) for _ in ps]
    n, fs = sum(g[0] for g in got), max(g[1] for g in got)
    for p in ps:
        p.join()
        assert p.exitcode == 0, p.exitcode
    for m in ms:
        m.close()
    return n, bs, SECS, fs


work = Path(tempfile.mkdtemp(prefix='efs-k474r-', dir=os.environ.get('TMPDIR')))
env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
c = Cluster(work, 'k474r', [1, 2, 3], env)
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='8G')
    c.wait_members([1, 2, 3], 3)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    for k, mode in enumerate(sys.argv[2:]):
        n, bs, t, fs = many(c, k) if mode == 'many4k' else one(c, k, mode)
        print(f'RATE {mode} ops={n} secs={t:.2f} ops_s={n / t:.0f} MiB_s={n * bs / MB / t:.3f} fsync_s={fs:.3f}', flush=True)
finally:
    c.stop_all()
    for log in c.mount_logs:  # a measurement build's counters
        for line in log.read_text(errors='replace').split('\n'):
            if 'k474-diag' in line:
                print('DIAG', log.stem, line, flush=True)
