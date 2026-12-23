#!/usr/bin/env python3
"""One mount: pwrite() 4 KiB into one of eight 128 KiB parts, fsync(), pread() that part, 500 times. Checks the bytes and
prints the mount's k500body line (refetch_count.py).
usage: refetch.py   (built tree: make all tests/faults/efsd; EFS_STORE_ROOT and TMPDIR set)"""
import os, random, re, sys, tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
import k33_daemons as k  # noqa: E402

PART, SLOT = 128 * 1024, 4096
work = Path(tempfile.mkdtemp(prefix='efs-k500f-', dir=os.environ.get('TMPDIR')))
c = k.Cluster(work, 'c', [1, 2, 3], {key: v for key, v in os.environ.items() if not key.startswith('EFS_FAULT_')})
try:
    c.start(1, join=None)
    c.start(2, join=1)
    c.start(3, join=1)
    c.wait_members([1, 2, 3], 3)
    a = k.Mount(c, 1, 'a')
    want = bytearray(os.urandom(8 * PART))
    with open(a.path / 'f', 'wb') as f:
        f.write(want)
        os.fsync(f.fileno())
    fd, rng, wrong = os.open(a.path / 'f', os.O_RDWR), random.Random(1), 0
    for i in range(500):
        off = rng.randrange(8 * PART // SLOT) * SLOT
        data = i.to_bytes(8, 'little') * (SLOT // 8)
        os.pwrite(fd, data, off)
        want[off:off + SLOT] = data
        os.fsync(fd)
        p = off // PART * PART
        wrong += os.pread(fd, PART, p) != want[p:p + PART]
    os.close(fd)
    a.close()
    got = re.findall(r'efs: k500body current=(\d+) refused=(\d+)', a.logp.read_text(errors='replace'))
    print('REFETCH wrong=%d current=%s refused=%s' % ((wrong,) + (got[-1] if got else ('noline',) * 2)))
finally:
    c.stop_all()
