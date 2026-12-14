#!/usr/bin/env python3
# K388 (d1): request lengths and the gap between the requests of one write() (needs gap.py). Run from the tree root.
# A pwrite()s 4 MiB, its buffer 1,488 B into a page, 200 times; then again while B appends to the same file.
import mmap, os, re, sys, tempfile, shutil, threading
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons
from k33_daemons import Cluster, Mount
k33_daemons.EFSD = k33_daemons.root / 'efsd'
MIB = 1 << 20
work = Path(tempfile.mkdtemp(prefix='k388g-')).resolve()
env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
env['EFS_TRANSPORT'] = 'tcp'
env.pop('K388_TURN', None)
c, mounts = Cluster(work, 'k388g', [1, 2, 3], env), []
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='8G')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    for g, to in zip((0, 2), (1, 3)):
        k33_daemons.place_leaders(c, to, groups=(g,))
    mounts = [Mount(c, 1, 'a-1', env=env), Mount(c, 2, 'a-2', env=env)]
    A, B = mounts
    m = mmap.mmap(-1, 4 * MIB + 8192)
    buf = memoryview(m)[1488:1488 + 4 * MIB]
    seen = 0
    for label in ('alone', 'B appending'):
        name = label.split()[0]
        (A.path / name).write_bytes(b'')
        done = threading.Event()

        def append():
            fd = os.open(B.path / name, os.O_WRONLY | os.O_APPEND)
            while not done.is_set():
                os.write(fd, b'b' * 4096)
                os.fsync(fd)
            os.close(fd)
        t = threading.Thread(target=append, daemon=True) if label != 'alone' else None
        if t:
            t.start()
        fd = os.open(A.path / name, os.O_WRONLY)
        for i in range(200):
            os.pwrite(fd, buf, (i % 8) * 4 * MIB)
        os.close(fd)
        done.set()
        if t:
            t.join(60)
        lines = A.logp.read_text(errors='replace').splitlines()
        got = [re.search(r'len=(\d+) us=(\d+)', ln) for ln in lines if 'K388 gap' in ln][seen:]
        seen += len(got)
        got = [x for x in got if int(x.group(1)) != MIB - 1488]  # a call's first request: that gap is between calls
        us = sorted(int(x.group(2)) for x in got)
        lens = sorted({int(x.group(1)) for x in got})
        print(f'GAP {label}: n={len(us)} min={us[0]} median={us[len(us) // 2]} p99={us[len(us) * 99 // 100]} max={us[-1]} us; '
              f'continuation lengths {lens}', flush=True)
finally:
    for x in mounts:
        x.closing = True
        x.close()
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
