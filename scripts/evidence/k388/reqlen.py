#!/usr/bin/env python3
# K388: the request lengths mount A sees for one write call of each shape (run in a tree with the trace.py lines).
import mmap, os, re, sys, tempfile, shutil, time
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons
from k33_daemons import Cluster, Mount
k33_daemons.EFSD = k33_daemons.root / 'efsd'
MIB = 1 << 20
work = Path(tempfile.mkdtemp(prefix='k388r-')).resolve()
env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
env['EFS_TRANSPORT'] = 'tcp'
c, mounts = Cluster(work, 'k388r', [1, 2, 3], env), []


def page(n):
    m = mmap.mmap(-1, n)
    m[:] = b'x' * n
    return memoryview(m)


try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='8G')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    mounts = [Mount(c, 1, 'a-1', env=env)]
    big = page(4 * MIB)
    cases = [('pwrite 4 MiB aligned', 0, lambda fd: os.pwrite(fd, big, 0)),
             ('writev 600 x 100 B', 0, lambda fd: os.writev(fd, [b'y' * 100 for _ in range(600)])),
             ('writev 4096 B + 1 MiB', 0, lambda fd: os.writev(fd, [bytes(4096), page(MIB)])),
             ('O_DIRECT pwrite 4 MiB aligned', os.O_DIRECT, lambda fd: os.pwrite(fd, big, 0))]
    seen = 0
    for n, (what, flag, call) in enumerate(cases):
        fd = os.open(mounts[0].path / f'f{n}', os.O_WRONLY | os.O_CREAT | flag, 0o644)
        got = call(fd)
        os.close(fd)
        time.sleep(1)
        lens = [int(x) for x in re.findall(r'K388 req off=\d+ len=(\d+)', mounts[0].text())]
        print(f'{what}: returned {got}; request lengths {lens[seen:]}', flush=True)
        seen = len(lens)
finally:
    for m in mounts:
        m.closing = True
        m.close()
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
