#!/usr/bin/env python3
"""K187 with metadata unreachable: one mount (mapttl-client, freshness 0) reads a file it holds open at its end, with
two of three members stopped. Prints what read() and fstat() return and after how long. Run from a built tree."""
import errno, os, shutil, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons
from k33_daemons import Cluster, Mount

env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
N = 100000
work = Path(tempfile.mkdtemp(prefix='efs-eof-', dir=os.environ.get('TMPDIR')))
c = Cluster(work, 'eof', [1, 2, 3], env)


def timed(name, call):
    start = time.monotonic()
    try:
        got = call()
    except OSError as e:
        got = f'errno {errno.errorcode[e.errno]}'
    print(f'{name}: {got} after {time.monotonic() - start:.3f} s', flush=True)


try:
    c.start(1)
    for i in (2, 3):
        c.start(i, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    k33_daemons.FUSE = Path.cwd() / 'tests/faults/mapttl-client'
    B = Mount(c, 1, 'b', env=dict(env, EFS_FAULT_MAP_TTL_MS='0'))
    with open(B.path / 'f', 'wb') as f:
        f.write(b'x' * N)
    fd = os.open(B.path / 'f', os.O_RDONLY)
    assert os.pread(fd, 2 * N, 0) == b'x' * N
    timed('healthy: read at end', lambda: f'{len(os.pread(fd, 4096, N))} bytes')
    c.stop(2)
    c.stop(3)
    for n in (1, 2):
        timed(f'no quorum, read {n} at end', lambda: f'{len(os.pread(fd, 4096, N))} bytes')
    timed('no quorum, fstat', lambda: f'size {os.fstat(fd).st_size}')
finally:
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
