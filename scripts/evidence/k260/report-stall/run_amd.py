#!/usr/bin/env python3
"""K260 REPORT stall, functional probe run (counts, not timings): 3 members + one mount, sequential 1 MiB write() of
GIB GiB with a final fsync(). Run from the root of a tree built with probe.py, with EFS_STORE_ROOT set to the run's store
directory. Prints each write() of SLOW_MS or more with CLOCK_MONOTONIC us (the probe lines use the same clock) and
leaves the client's log (rstall lines) in OUT. Usage: EFS_STORE_ROOT=/data1/efs/runs/<run> run_amd.py GIB OUT"""
import os, sys, time, hashlib, tempfile
from pathlib import Path
sys.path.insert(0, 'tests')
from k33_daemons import Cluster, Mount, place_leaders  # noqa: E402
gib = float(sys.argv[1]); out = Path(sys.argv[2]); out.mkdir(parents=True, exist_ok=True)
SLOW_MS = float(os.environ.get('SLOW_MS', '5'))
work = Path(tempfile.mkdtemp(prefix='efs-k260rs-', dir=os.environ.get('TMPDIR', '/tmp')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
c = Cluster(work, 'c', [1, 2, 3], env)
try:
    c.start(1); c.start(2, join=1); c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    place_leaders(c, 1)
    m = Mount(c, 1, 'w', env=env)
    buf = os.urandom(1 << 20)
    n = int(gib * 1024)
    h = hashlib.sha256()
    fd = os.open(m.path / 'f', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    slow = []
    t0 = time.clock_gettime_ns(time.CLOCK_MONOTONIC)
    for i in range(n):
        a = time.clock_gettime_ns(time.CLOCK_MONOTONIC)
        assert os.write(fd, buf) == len(buf)
        b = time.clock_gettime_ns(time.CLOCK_MONOTONIC)
        h.update(buf)
        if (b - a) >= SLOW_MS * 1e6:
            slow.append((a // 1000, (b - a) // 1000))
    f0 = time.clock_gettime_ns(time.CLOCK_MONOTONIC)
    os.fsync(fd)
    f1 = time.clock_gettime_ns(time.CLOCK_MONOTONIC)
    os.close(fd)
    print(f'write_s={(f0 - t0) / 1e9:.2f} fsync_ms={(f1 - f0) / 1e6:.1f} slow_n={len(slow)} slow_total_s={sum(d for _, d in slow) / 1e6:.2f}')
    with open(out / 'slow.txt', 'w') as f:
        for s, d in slow:
            f.write(f'{s} {d}\n')
    (out / 'client.log').write_text(m.text())
    m.close()
    m2 = Mount(c, 1, 'r', env=env)
    h2 = hashlib.sha256(open(m2.path / 'f', 'rb').read()).hexdigest()
    print('sha256 after remount', 'identical' if h2 == h.hexdigest() else 'DIFFER')
    m2.close()
finally:
    c.stop_all()
