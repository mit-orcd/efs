#!/usr/bin/env python3
"""K341 fast-disk check (no sync-delay shim). Two cases on one 3-member cluster with split leaders, run through the
harness of tests/test_k236_cross_mount.py (tree built with `make all tests/faults/efsd`, EFS_STORE_ROOT set):
  write MIB  one mount writes one MIB-MiB file with 1 MiB pwrite()s and fsync()s it; prints WRITE_GIBS (write..last fsync)
  stat SECS  the load of stat_beside_creates (4 mounts x 8 create+close threads), then another mount's stat() of a file
             the loaded mount holds open (12 KiB unstored), repeated for SECS s; prints STAT_N/P50_US/P95_US/MAX_US
Both print READ_TIMEOUT_TOTAL (leader, no round pending; needs EFS_READ_PROF=1 for the stat case).
Usage: fast_disk.py write 1024 | fast_disk.py stat 20"""
import os, sys, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import test_k236_cross_mount as t

MODE, ARG = sys.argv[1], int(sys.argv[2])
assert MODE in ('write', 'stat'), MODE


def count(cluster):
    allt = idle = 0
    for log in sorted(Path(cluster.dir).glob('n*.log')):
        lines = [l for l in log.read_text(errors='replace').splitlines() if 'admitted-read-timeout' in l]
        allt += len(lines)
        idle += sum(1 for l in lines if ' role=2 ' in l and ' pending=0 ' in l)
    print('READ_TIMEOUT_TOTAL all=%d leader_pending0=%d' % (allt, idle), flush=True)


def writer(cluster):
    m = t.mount(cluster, 1, 'writer')
    buf = os.urandom(1 << 20)
    fd = os.open(m.path / 'big', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    t0 = time.monotonic()
    for i in range(ARG):
        assert os.pwrite(fd, buf, i << 20) == len(buf)
    os.fsync(fd)
    took = time.monotonic() - t0
    os.close(fd)
    print('WRITE_GIBS %.4f (%d MiB in %.2f s)' % (ARG / 1024 / took, ARG, took), flush=True)


def stat_case(cluster):
    creator, other = t.mount(cluster, 1, 'creator'), t.mount(cluster, 2, 'other')
    loaded = [creator] + [t.mount(cluster, n, f'loaded{n}') for n in (2, 3, 1)]
    new = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    os.mkdir(creator.path / 'held')
    dirs = [m.path / f'load{n}-{i}' for n, m in enumerate(loaded) for i in range(8)]
    for d in dirs:
        os.mkdir(d)
    stop, made = threading.Event(), [0] * len(dirs)

    def load(i):
        while not stop.is_set():
            os.close(os.open(dirs[i] / f'f{made[i]}', new, 0o644))
            made[i] += 1
    threads = [threading.Thread(target=load, args=(i,)) for i in range(len(dirs))]
    for th in threads:
        th.start()
    lat = []
    try:
        time.sleep(1)
        fd = os.open(creator.path / 'held' / 'open', new, 0o644)
        for i in range(3):
            os.pwrite(fd, b'd' * 4096, i * 4096)
        end = time.monotonic() + ARG
        while time.monotonic() < end:
            s = time.monotonic()
            size = os.stat(other.path / 'held' / 'open').st_size
            lat.append((time.monotonic() - s) * 1e6)
            assert size == 12288, size
            time.sleep(0.01)
        os.close(fd)
    finally:
        stop.set()
        for th in threads:
            th.join()
    lat.sort()
    print('STAT_N %d P50_US %d P95_US %d MAX_US %d CREATED %d' % (
        len(lat), lat[len(lat) // 2], lat[int(len(lat) * .95)], lat[-1], sum(made)), flush=True)


def case(cluster):
    t.k.place_leaders(cluster, 1, groups=(0,))
    t.k.place_leaders(cluster, 2, groups=(2,))
    try:
        (writer if MODE == 'write' else stat_case)(cluster)
    finally:
        count(cluster)


t.stat_beside_creates = case
sys.argv = [sys.argv[0], '--stat-beside-creates']
raise SystemExit(t.main())
