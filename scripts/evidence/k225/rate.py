#!/usr/bin/env python3
"""K225 rate cells, release daemons: three members on loopback, one mount, one file each.

  rewrite  256 MiB stored, then four passes of 1 MiB sequential write()s over it with no fsync() between; one fsync()
  patch    64 MiB, four passes of: write() a whole 128 KiB chunk, write() 4 KiB of it at 8192; fsync() after each pass
  synced   the same with all whole write()s of a pass, fsync(), then all the 4 KiB ones, fsync()
  tomb     patch, on a file each chunk of which first carried a 4 KiB span (stored whole, 4 KiB, whole, each synced)

One line per cell: MiB/s of the timed part, the client's report-stale lines and the sum of their replayed= counts.
Usage (tree built with `make all`): scripts/evidence/k185/gate_ports.py scripts/evidence/k225/rate.py [CELL..]
Without a CELL: rewrite and patch."""
import os, re, shutil, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons
from k33_daemons import Cluster, Mount, root

k33_daemons.EFSD, k33_daemons.FUSE = root / 'efsd', root / 'efs-fuse'
CS, MIB = 128 * 1024, 1 << 20
work = Path(tempfile.mkdtemp(prefix='efs-k225-rate-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
c = Cluster(work, 'k225', [1, 2, 3], env)


def cell(m, name, size, passes, step):
    fd = os.open(m.path / name, os.O_RDWR | os.O_CREAT, 0o644)
    data = os.urandom(MIB)
    if name == 'rewrite':
        for off in range(0, size, MIB):
            assert os.pwrite(fd, data, off) == MIB
        os.fsync(fd)
    if name == 'tomb':
        for n in (step, 4096, step):
            for off in range(0, size, step):
                assert os.pwrite(fd, data[:n], off) == n
            os.fsync(fd)
    mark, t0 = len(m.text()), time.monotonic()
    for _ in range(passes):
        for off in range(0, size, step):
            assert os.pwrite(fd, data[:step], off) == step
            if name in ('patch', 'tomb'):
                assert os.pwrite(fd, data[-4096:], off + 8192) == 4096
        if name == 'synced':
            os.fsync(fd)
            for off in range(0, size, step):
                assert os.pwrite(fd, data[-4096:], off + 8192) == 4096
        if name != 'rewrite':
            os.fsync(fd)
    os.fsync(fd)
    s = time.monotonic() - t0
    os.close(fd)
    log = m.text()[mark:]
    stale = [x for x in log.splitlines() if 'report-stale' in x]
    replayed = sum(int(n) for x in stale for n in re.findall(r'replayed=(\d+)', x))
    print(f'RATE {name} mibps={passes * size / MIB / s:.1f} seconds={s:.2f} stale_lines={len(stale)} '
          f'replayed={replayed}', flush=True)


try:
    c.start(1, quota='16G'); c.start(2, join=1, quota='16G'); c.start(3, join=1, quota='16G')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    m = Mount(c, 1, 'mnt')
    for name in sys.argv[1:] or ['rewrite', 'patch']:
        cell(m, name, *((256 * MIB, 4, MIB) if name == 'rewrite' else (64 * MIB, 4, CS)))
finally:
    c.stop_all()
    if sys.exc_info()[0] is None:
        shutil.rmtree(work, ignore_errors=True)
    else:
        print('kept', work)
