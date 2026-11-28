#!/usr/bin/env python3
"""read_cost.py TREE: what a client read costs on a file overwritten once with O_TRUNC (the K185 checks run there).

Three members on loopback from TREE's binaries, daemons on 18900 to 18999. Mount a (member 1) writes 128 MiB twice
(the second time through O_TRUNC), mount b (member 2) reads it with O_DIRECT so every read reaches the client:
sequential 1 MiB preads of the whole file, then 20,000 4 KiB preads at seeded random offsets. One round to warm the
mapping, then 15 timed rounds; median and best round are printed. Run base and fix alternately and compare the two lines.
"""
import mmap, os, random, shutil, statistics, sys, tempfile, time
from pathlib import Path
tree = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(tree / 'tests'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402
import itertools, socket  # noqa: E402

PORTS = itertools.count(18900)


def free_port(host=k.HOST, udp=False):
    for port in PORTS:
        assert port <= 18999, 'no free port left in 18900..18999'
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM if udp else socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
            except OSError:
                continue
        return port


k.free_port = free_port
assert k.fuse_ok() and k.root == tree, (k.root, tree)
M = 1 << 20
SIZE, SMALL, ROUNDS = 128 * M, 20000, 15
env = {key: value for key, value in os.environ.items() if not key.startswith('EFS_')}
env['EFS_TRANSPORT'] = 'tcp'
work = Path(tempfile.mkdtemp(prefix='efs-k185c-', dir=os.environ.get('TMPDIR')))
c = k.Cluster(work, 'k185c', [1, 2, 3], env)
try:
    c.start(1)
    for i in (2, 3):
        c.start(i, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    A = k.Mount(c, 1, 'a')
    block = os.urandom(M)
    for _ in range(2):
        with open(A.path / 'f', 'wb') as f:
            for _ in range(SIZE // M):
                f.write(block)
    B = k.Mount(c, 2, 'b')
    fd = os.open(B.path / 'f', os.O_RDONLY | os.O_DIRECT)
    big, small = mmap.mmap(-1, M), mmap.mmap(-1, 4096)
    seq, rnd = [], []
    for round_ in range(ROUNDS + 1):
        t = time.perf_counter()
        for off in range(0, SIZE, M):
            assert os.preadv(fd, [big], off) == M
        seq.append(SIZE / M / (time.perf_counter() - t))
        assert big[:] == block
        rng = random.Random(185)
        offs = [rng.randrange(SIZE // 4096) * 4096 for _ in range(SMALL)]
        t = time.perf_counter()
        for off in offs:
            assert os.preadv(fd, [small], off) == 4096
        rnd.append((time.perf_counter() - t) / SMALL * 1e6)
    os.close(fd)
    B.close()
    A.close()
    print(f'COST {tree.name} seq_1m_MiB_s median={statistics.median(seq[1:]):.0f} best={max(seq[1:]):.0f} '
          f'rand_4k_us median={statistics.median(rnd[1:]):.1f} best={min(rnd[1:]):.1f}')
    print(f'ROUNDS {tree.name} seq={[round(x) for x in seq[1:]]} rand={[round(x, 1) for x in rnd[1:]]}')
finally:
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
