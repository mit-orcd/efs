#!/usr/bin/env python3
"""K454: file create rate of one built tree, to compare before and after the change.

Three members on one host (TCP, fault build), one mount on member 1, both group leaders on member 1. Eight
processes create N empty files in one directory, once in a plain (LOCAL) and once in a HASHED directory, each on
a fresh cluster. Prints one RATE line per layout. Alternate the two trees on one host that holds nothing else.

Usage: EFS_STORE_ROOT=<run> TMPDIR=<run>/tmp EFS_MOUNT_ROOT=<mount root> create_rate.py TREE [N]
TREE is built with `make all tests/faults/efsd`.
"""
import multiprocessing, os, shutil, subprocess, sys, tempfile, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
N = int(sys.argv[2]) if len(sys.argv) > 2 else 40000
P = 8
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402


def create(d, first):
    for n in range(first, N, P):
        os.close(os.open(f'{d}/f{n:06d}', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))


def run(layout):
    work = Path(tempfile.mkdtemp(prefix='efs-k454-rate-', dir=os.environ.get('TMPDIR')))
    env = {a: b for a, b in os.environ.items() if not a.startswith('EFS_TEST_')}
    env['EFS_TRANSPORT'] = 'tcp'
    if layout == 'hashed':
        env['EFS_FAULT_DIR_SPREAD_MIN'] = '4'
    ids = [1, 2, 3]
    c = k.Cluster(work, 'c', ids, env)
    m = None
    try:
        c.start(1, quota='8G')
        for i in ids[1:]:
            c.start(i, join=1, quota='8G')
        c.wait_voters(ids, lambda n, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0, 2), timeout=15)
        m = k.Mount(c, 1, 'm')
        d = m.path / 'd'
        d.mkdir()
        ctx = multiprocessing.get_context('fork')
        procs = [ctx.Process(target=create, args=(d, i)) for i in range(P)]
        start = time.monotonic()
        for p in procs:
            p.start()
        for p in procs:
            p.join()
        took = time.monotonic() - start
        assert all(p.exitcode == 0 for p in procs), [p.exitcode for p in procs]
        assert len(os.listdir(d)) == N
        print(f'RATE tree={tree.name} layout={layout} files={N} seconds={took:.2f} per_second={N / took:.0f}',
              flush=True)
    finally:
        if m is not None:
            subprocess.run(['fusermount3', '-u', str(m.path)], check=False)
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)


for layout in ('plain', 'hashed'):
    run(layout)
