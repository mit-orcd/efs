#!/usr/bin/env python3
"""Evidence only (K191): what appends from many threads to one file cost, one efs-fuse binary against another.

Three members on one host over loopback TCP; the same cluster for both arms. Each round mounts one binary, appends
to a fresh file from 16 threads (own O_APPEND descriptors, 4 KiB each), unmounts. Arms alternate A B B A, so a
drift of the store or the host falls on both. One discarded warm-up round first. The kernel lets one O_APPEND write
of an inode into the daemon at a time (append_serial.py), so the figure is the rate of that queue.

Prints one line per round and, at the end, per arm the median rate, its halves (the A rounds' first half against the
second shows the spread of one binary) and B/A. Criterion, fixed before the first comparing run (K171 page,
section 33): first the same binary as both arms must give |B/A - 1| <= 3 %, else the measurement cannot decide at
3 % and takes more rounds; then PASS when the median rate of B is at least 97 % of A's.

usage (in a built tree): python3 scripts/evidence/k171/append_cost.py <efs-fuse A> <efs-fuse B> [rounds per arm]
[appends per thread]
"""
import os, shutil, statistics, sys, tempfile, threading, time
from pathlib import Path

root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
import k33_daemons as k  # noqa: E402

arms = {'A': Path(sys.argv[1]).resolve(), 'B': Path(sys.argv[2]).resolve()}
ROUNDS = int(sys.argv[3]) if len(sys.argv) > 3 else 8
EACH = int(sys.argv[4]) if len(sys.argv) > 4 else 150
THREADS, REC = 16, 4096


def measure(path):
    """(appends per second, median and 99th percentile of one write in ms, seconds to close all descriptors)"""
    fds = [os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644) for _ in range(THREADS)]
    times, errors = [], []
    go = threading.Barrier(THREADS + 1)

    def run(i):
        b = bytes([65 + i]) * REC
        mine = []
        go.wait()
        for _ in range(EACH):
            t = time.monotonic()
            try:
                assert os.write(fds[i], b) == REC
            except (OSError, AssertionError) as e:
                errors.append(repr(e))
                break
            mine.append(time.monotonic() - t)
        times.extend(mine)
    t = [threading.Thread(target=run, args=(i,)) for i in range(THREADS)]
    for x in t:
        x.start()
    go.wait()
    start = time.monotonic()
    for x in t:
        x.join()
    wall = time.monotonic() - start
    for fd in fds:
        os.close(fd)
    closed = time.monotonic() - start - wall
    assert not errors, errors[:3]
    assert os.stat(path).st_size == THREADS * EACH * REC, os.stat(path).st_size
    times.sort()
    return len(times) / wall, 1000 * times[len(times) // 2], 1000 * times[len(times) * 99 // 100], closed


work = Path(tempfile.mkdtemp(prefix='efs-k191-cost-'))
env = dict(os.environ, EFS_TRANSPORT='tcp')
c = k.Cluster(work, 'cost', [1, 2, 3], env)
rates = {'A': [], 'B': []}
p50 = {'A': [], 'B': []}
ok = False
try:
    c.start(1, quota='4G')
    for i in (2, 3):
        c.start(i, join=1, quota='4G')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    order = ['A'] + ['ABBA'[i % 4] for i in range(2 * ROUNDS)]
    for n, arm in enumerate(order):
        k.FUSE = arms[arm]
        m = k.Mount(c, 1, 'm%d' % n, env=env)
        rate, med, high, closed = measure(m.path / ('f%d' % n))
        m.close()
        print('round %2d %s %s rate=%.1f/s p50=%.2fms p99=%.2fms close=%.2fs'
              % (n, arm, 'warm-up' if not n else '       ', rate, med, high, closed), flush=True)
        if n:
            rates[arm].append(rate)
            p50[arm].append(med)
    ok = True
finally:
    c.stop_all()
    if ok:
        shutil.rmtree(work, ignore_errors=True)
    else:
        print('fixture kept:', work)
for arm in 'AB':
    r = rates[arm]
    half = len(r) // 2
    print('%s %s rounds=%d median=%.1f/s first-half=%.1f second-half=%.1f min=%.1f max=%.1f p50-median=%.2fms'
          % (arm, arms[arm], len(r), statistics.median(r), statistics.median(r[:half]),
             statistics.median(r[half:]), min(r), max(r), statistics.median(p50[arm])))
print('B/A median rate = %.4f' % (statistics.median(rates['B']) / statistics.median(rates['A'])))
