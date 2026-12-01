#!/usr/bin/env python3
"""K212 review follow-up 1(a), probe (not a gate): is a writer's cached image ever used for a row with a peer's span?

Three members on loopback. Mount A (tests/faults/mapttl-client, a pulled mapping trusted 600 s) writes one whole chunk,
fsync()s it, writes two separate 4 KiB ranges and fsync()s again: that flush stores a whole new image (a fold), which A
keeps in its cache. A whole write of a new chunk does not leave one. Mount B adds a 4 KiB span and fsync()s. A reads the chunk before
B's write, after it on the held descriptor, and after open(). Prints whether the bytes are the expected ones and, on a
tree patched with writer_image_trace.py, which cached image A stored and used in each step.
Run at the root of a built tree on a Linux host with FUSE: python3 scripts/evidence/k212/writer_image_probe.py
"""
import collections, hashlib, os, shutil, sys, tempfile
from pathlib import Path
root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount  # noqa: E402

BLK, PAGE = 1 << 17, 4096
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_') and k != 'EFS_IO_STATS'}
env['EFS_TRANSPORT'] = 'tcp'


def content(seed, n):
    return hashlib.shake_256(seed.encode()).digest(n)


def pages(fd):
    return b''.join(os.pread(fd, PAGE, at) for at in range(0, BLK, PAGE))


def traced(m):
    return [line.split('k212-trace ', 1)[1] for line in m.text().splitlines() if 'k212-trace ' in line]


work = Path(tempfile.mkdtemp(prefix='efs-k212w-', dir=os.environ.get('TMPDIR')))
c = Cluster(work, 'k212w', [1, 2, 3], env)
try:
    c.start(1)
    for i in (2, 3):
        c.start(i, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    B = Mount(c, 2, 'b')
    plain, k33_daemons.FUSE = k33_daemons.FUSE, root / 'tests/faults/mapttl-client'
    try:
        A = Mount(c, 1, 'a', env=dict(env, EFS_FAULT_MAP_TTL_MS='600000'))
    finally:
        k33_daemons.FUSE = plain
    for run in range(3):
        old, span, two = content(f'old {run}', BLK), content(f'span {run}', PAGE), content(f'two {run}', PAGE)
        done = [len(traced(A))]
        a = os.open(A.path / f'p{run}', os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
        assert os.pwrite(a, old, 0) == BLK
        os.fsync(a)
        for at in (4 * PAGE, 20 * PAGE):
            assert os.pwrite(a, two, at) == PAGE
            old = old[:at] + two + old[at + PAGE:]
        os.fsync(a)
        new = old[:2 * PAGE] + span + old[3 * PAGE:]

        def step(what, fd, want):
            ok = [pages(fd) == want for _ in range(3)]
            lines = traced(A)
            seen = collections.Counter(lines[done[0]:])
            done[0] = len(lines)
            print(f'run {run}, {what}: {"new" if want == new else "old"} bytes {all(ok)}',
                  *(f'    {n} x {line}' for line, n in seen.items()), sep='\n', flush=True)

        step('A after its fsync()', a, old)
        b = os.open(B.path / f'p{run}', os.O_RDWR)
        assert os.pwrite(b, span, 2 * PAGE) == PAGE
        os.fsync(b)
        os.close(b)
        step('held descriptor after B', a, old)
        a2 = os.open(A.path / f'p{run}', os.O_RDONLY)
        step('after open()', a2, new)
        os.close(a2)
        os.close(a)
    A.close()
    B.close()
finally:
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
