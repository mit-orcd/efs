#!/usr/bin/env python3
"""K603 mounted cells on a private 3-member loopback cluster. Needs EFS_STORE_ROOT; EFS_TRANSPORT=rdma for RDMA.

  append_cells.py check       two mounts append 4 KiB O_APPEND records to one file; appends after a truncate that grew
                              the file; all read through a third, fresh mount
  append_cells.py speed [N]   N 4 KiB appends (default 16384) to one file, then N more, 31 to a file: client CPU
                              seconds per GiB for each; N more over 16 files at once; 1 GiB of 1 MiB write()s: MiB/s
K603_FUSE names another efs-fuse binary (the base's).
"""
import os, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons
from k33_daemons import Cluster, Mount

k33_daemons.EFSD = k33_daemons.root / 'efsd'
if os.environ.get('K603_FUSE'):
    k33_daemons.FUSE = Path(os.environ['K603_FUSE'])
CS, REC, MiB = 128 * 1024, 4096, 1 << 20


def rec(m, t, i):
    return (b'%d-%d-%06d;' % (m, t, i)).ljust(REC, bytes([33 + (m * 40 + t * 7 + i) % 90]))


def check(c, env):
    a, b = Mount(c, 1, 'a', env=env), Mount(c, 2, 'b', env=env)
    bad, n = [], 300

    def writer(mnt, m, t):
        try:
            fd = os.open(mnt.path / 'log', os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
            for i in range(n):
                assert os.write(fd, rec(m, t, i)) == REC
                if i % 50 == 49:
                    os.fsync(fd)
            os.fsync(fd)
            os.close(fd)
        except BaseException as e:
            bad.append(f'mount {m} thread {t}: {e!r}')

    th = [threading.Thread(target=writer, args=(mnt, m, t)) for m, mnt in enumerate((a, b)) for t in range(2)]
    for x in th:
        x.start()
    for x in th:
        x.join()
    assert not bad, bad

    # A truncate that grew the file, then an append: the gap reads as zeros. Other writes first, so that the
    # pool's buffers hold old bytes.
    for i in range(4):
        (a.path / f'old{i}').write_bytes(b'q' * (4 * MiB))
    want = {}
    for name, grown in (('mid', 5000), ('across', CS - 100), ('far', 5 * CS + 7)):
        fd = os.open(a.path / name, os.O_WRONLY | os.O_CREAT, 0o644)
        assert os.write(fd, b'h' * 100) == 100
        os.fsync(fd)
        os.ftruncate(fd, grown)
        ap = os.open(a.path / name, os.O_WRONLY | os.O_APPEND)
        assert os.write(ap, b'z' * REC) == REC
        os.fsync(ap)
        os.close(ap)
        os.close(fd)
        want[name] = b'h' * 100 + bytes(grown - 100) + b'z' * REC

    fresh = Mount(c, 3, 'r', env=env)
    data = (fresh.path / 'log').read_bytes()
    assert len(data) == 4 * n * REC, (len(data), 4 * n * REC)
    got = sorted(data[i:i + REC] for i in range(0, len(data), REC))
    assert got == sorted(rec(m, t, i) for m in range(2) for t in range(2) for i in range(n)), 'a record is torn, lost or twice'
    for name, w in want.items():
        g = (fresh.path / name).read_bytes()
        assert g == w, (name, len(g), len(w), next((i for i, (x, y) in enumerate(zip(g, w)) if x != y), None))
    print(f'check: PASS ({4 * n} records each exactly once; gap zeros in {", ".join(want)})')


def cpu(mnt):
    f = Path(f'/proc/{mnt.p.pid}/stat').read_text().rsplit(')', 1)[1].split()
    return (int(f[11]) + int(f[12])) / os.sysconf('SC_CLK_TCK')


def speed(c, env, count):
    a = Mount(c, 1, 'a', env=env)
    fd = os.open(a.path / 'log', os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    data = b'z' * REC
    c0, t0 = cpu(a), time.time()
    for _ in range(count):
        assert os.write(fd, data) == REC
    os.fsync(fd)
    c1, t1 = cpu(a), time.time()
    append_s = t1 - t0
    os.close(fd)
    # The tail cell: 31 appends into one chunk of a file, no fsync; new file after that.
    files = max(1, count // 31)
    c2 = cpu(a)
    for f in range(files):
        tfd = os.open(a.path / f'tail{f}', os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        for _ in range(31):
            assert os.write(tfd, data) == REC
        os.close(tfd)
    c3 = cpu(a)
    # Many files at once: 16 writer threads, a file each, no fsync (a taken body is cleared under its shard's lock).
    each = max(1, count // 16)

    def one(k):
        mfd = os.open(a.path / f'many{k}', os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        for _ in range(each):
            assert os.write(mfd, data) == REC
        os.close(mfd)

    th = [threading.Thread(target=one, args=(k,)) for k in range(16)]
    c4, t4 = cpu(a), time.time()
    for x in th:
        x.start()
    for x in th:
        x.join()
    c5, t5 = cpu(a), time.time()
    for k in range(16):
        assert (a.path / f'many{k}').stat().st_size == each * REC, f'many{k} is short'
    fd = os.open(a.path / 'plain', os.O_WRONLY | os.O_CREAT, 0o644)
    block = os.urandom(MiB)
    t1 = time.time()
    for _ in range(1024):
        assert os.write(fd, block) == MiB
    os.fsync(fd)
    t2 = time.time()
    os.close(fd)
    print(f'speed: append_cpu_s_per_GiB={(c1 - c0) * (1 << 30) / (count * REC):.1f} append_s={append_s:.1f} '
          f'tail_cpu_s_per_GiB={(c3 - c2) * (1 << 30) / (files * 31 * REC):.1f} '
          f'many_cpu_s_per_GiB={(c5 - c4) * (1 << 30) / (16 * each * REC):.1f} many_s={t5 - t4:.1f} plain_MiB_s={1024 / (t2 - t1):.0f}')


work = Path(tempfile.mkdtemp(prefix='k603-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
c = Cluster(work, 'c', [1, 2, 3], env)
try:
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    if sys.argv[1] == 'check':
        check(c, env)
    else:
        speed(c, env, int(sys.argv[2]) if len(sys.argv) > 2 else 16384)
finally:
    c.stop_all()
