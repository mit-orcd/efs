#!/usr/bin/env python3
"""open_cost.py [ROUNDS]: time of open(O_WRONLY|O_TRUNC) on one mount, alone and 8 at once (default 200 rounds).
Then, alone on an empty file, its parts as separate calls: open(O_WRONLY) and ftruncate(0).

Three members, one mount through member 1, which leads both groups (so runs compare), TCP. empty: the file is already empty. stored: 1 MiB written and close()d before each open().
8 at once: 8 threads, each on its own file, released together before every open(). Prints per case the number of calls,
the median and the worst time of the open() call alone, in ms. Run from the root of a built tree.
"""
import os, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / 'tests'))
from k33_daemons import Cluster, Mount, fuse_ok, place_leaders  # noqa: E402

ROUNDS = int(sys.argv[1]) if len(sys.argv) > 1 else 200
assert fuse_ok(), 'NOTRUN: FUSE unavailable'
work = Path(tempfile.mkdtemp(prefix='efs-k207-cost-', dir=os.environ.get('TMPDIR'))).resolve()
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
c = Cluster(work, 'k207cost', [1, 2, 3], env)


def worker(p, stored, barrier, took):
    data = bytes([7]) * (1 << 20)
    for _ in range(ROUNDS):
        if stored:
            fd = os.open(p, os.O_WRONLY)
            assert os.pwrite(fd, data, 0) == len(data)
            os.close(fd)
        barrier.wait(120)
        t = time.monotonic()
        fd = os.open(p, os.O_WRONLY | os.O_TRUNC)
        took.append((time.monotonic() - t) * 1000)
        assert os.fstat(fd).st_size == 0
        os.close(fd)


try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_members([1, 2, 3], 3)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    place_leaders(c, 1)
    m = Mount(c, 1, 'w', env=env).path
    paths = [m / f'f{n}' for n in range(8)]
    for p in paths:
        os.close(os.open(p, os.O_WRONLY | os.O_CREAT, 0o644))
    for at_once in (1, 8):
        for case in ('empty', 'stored'):
            took, barrier = [], threading.Barrier(at_once)
            threads = [threading.Thread(target=worker, args=(p, case == 'stored', barrier, took), daemon=True)
                       for p in paths[:at_once]]
            for t in threads:
                t.start()
            for t in threads:
                t.join(600)
            assert len(took) == at_once * ROUNDS, (case, at_once, len(took), 'a thread failed')
            took.sort()
            print(f'open_cost {case} at_once {at_once}: n {len(took)} median {took[len(took) // 2]:.2f} '
                  f'worst {took[-1]:.2f} ms', flush=True)
    opened, cut = [], []
    for _ in range(ROUNDS):
        t = time.monotonic()
        fd = os.open(paths[0], os.O_WRONLY)
        t1 = time.monotonic()
        os.ftruncate(fd, 0)
        opened.append((t1 - t) * 1000)
        cut.append((time.monotonic() - t1) * 1000)
        os.close(fd)
    for name, took in (('open(O_WRONLY)', sorted(opened)), ('ftruncate(0)', sorted(cut))):
        print(f'open_cost part {name}: n {len(took)} median {took[len(took) // 2]:.2f} worst {took[-1]:.2f} ms', flush=True)
finally:
    c.stop_all()
