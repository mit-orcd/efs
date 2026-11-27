#!/usr/bin/env python3
"""read_back.py TREE: what a client pays to read back what it just wrote (the owned read-cache put, K185 L5).

Three members on loopback from TREE's binaries, daemons on 18900 to 18999, one mount (every EFS open is direct I/O,
so each read reaches the client). Four cases of 384 MiB, in 1 MiB calls: a new file (write, close, read), a file
overwritten through O_TRUNC (write, close, read), one descriptor (write, fsync, read), and a file read first and
then overwritten in place (write, fsync, read); and a fifth, `hot`: 64 files of 4 MiB each read back right after
its fsync. Printed per case: write and read seconds, and the fragment GETs the three members
served during the read (efs-mgmt io-stats get_chunk ops; a worker reports in batches of 64, so a count is rough to
a few hundred). Run base and fix alternately.
"""
import itertools, os, re, shutil, socket, subprocess, sys, tempfile, time
from pathlib import Path
tree = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402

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
M, N = 1 << 20, 384
env = {key: value for key, value in os.environ.items() if not key.startswith('EFS_')}
env['EFS_TRANSPORT'] = 'tcp'
work = Path(tempfile.mkdtemp(prefix='efs-k185b-', dir=os.environ.get('TMPDIR')))
c = k.Cluster(work, 'k185b', [1, 2, 3], env)


def gets():
    total = 0
    for i in (1, 2, 3):
        out = subprocess.run([str(k.MGMT), 'io-stats', c.ep(i)], capture_output=True, text=True, env=env,
                             timeout=30, check=True).stdout
        total += int(re.search(r'get_chunk\s+ops=(\d+)', out).group(1))
    return total


try:
    c.start(1)
    for i in (2, 3):
        c.start(i, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    A = k.Mount(c, 1, 'a')
    base = os.urandom(M)

    def block(seed, i):
        return (f'{seed}/{i:08d}'.encode() + base)[:M]

    for case in ('new', 'otrunc', 'samefd', 'inplace'):
        path = A.path / case
        if case in ('otrunc', 'inplace'):
            with open(path, 'wb') as f:
                for i in range(N if case == 'inplace' else 1):
                    f.write(block('first', i))
        if case == 'inplace':  # read first, so the chunk rows are the server's when they are overwritten
            with open(path, 'rb') as f:
                assert all(f.read(M) == block('first', i) for i in range(N))
        t = time.perf_counter()
        fd = os.open(path, os.O_RDWR | os.O_CREAT | (0 if case == 'inplace' else os.O_TRUNC), 0o644)
        for i in range(N):
            assert os.pwrite(fd, block(case, i), i * M) == M
        if case in ('samefd', 'inplace'):
            os.fsync(fd)
        else:
            os.close(fd)
        wrote = time.perf_counter() - t
        before = gets()
        t = time.perf_counter()
        if case not in ('samefd', 'inplace'):
            fd = os.open(path, os.O_RDONLY)
        for i in range(N):
            assert os.pread(fd, M, i * M) == block(case, i), (case, i)
        read = time.perf_counter() - t
        os.close(fd)
        print(f'READBACK {tree.name} {case} MiB={N} write_s={wrote:.2f} read_s={read:.2f} '
              f'read_MiB_s={N / read:.0f} gets={gets() - before}', flush=True)
        os.unlink(path)
    # hot: 64 files of 4 MiB, each read back on its descriptor right after fsync, inside the mapping's freshness
    before, read = gets(), 0.0
    for n in range(64):
        fd = os.open(A.path / f'hot{n}', os.O_RDWR | os.O_CREAT, 0o644)
        for i in range(4):
            assert os.pwrite(fd, block(f'hot{n}', i), i * M) == M
        os.fsync(fd)
        t = time.perf_counter()
        for i in range(4):
            assert os.pread(fd, M, i * M) == block(f'hot{n}', i), (n, i)
        read += time.perf_counter() - t
        os.close(fd)
    print(f'READBACK {tree.name} hot MiB=256 read_s={read:.2f} read_MiB_s={256 / read:.0f} gets={gets() - before}',
          flush=True)
    A.close()
finally:
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
