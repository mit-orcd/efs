#!/usr/bin/env python3
"""U1 N4: sequential write throughput and CPU, wave 105 against the U1 branch.

Needs two built trees (plain `make all efsd`; no fault hooks) on a Linux FUSE
host: --base (wave 105) and --branch. Alternating runs on a private three-member
TCP cluster per run: a SIZE_MIB file written in 1 MiB writes through one mount,
then fsync. Data is a pre-generated random block (every chunk non-zero) or
zeros (the old zero-chunk no-PUT shortcut). Reports MiB/s and CPU seconds
(utime+stime) of efs-fuse and of the three efsd processes per run. Run in screen;
raw output stays outside Git (--out), summarise it on a status page.
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

TICKS = os.sysconf('SC_CLK_TCK')


def cpu(pid):
    f = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
    return (int(f[11]) + int(f[12])) / TICKS


def run_one(tree, work, kind, size_mib, tag):
    k.EFSD, k.FUSE, k.MGMT = tree / 'efsd', tree / 'efs-fuse', tree / 'efs-mgmt'
    env = dict(os.environ, EFS_TRANSPORT='tcp')
    c = k.Cluster(work, tag, (1, 2, 3), env)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='32G')
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        m = k.Mount(c, 1, 'w', env=env)
        block = bytes(1 << 20) if kind == 'zero' else os.urandom(1 << 20)
        fuse0 = cpu(m.p.pid)
        d0 = {i: cpu(c.procs[i].pid) for i in (1, 2, 3)}
        t0 = time.monotonic()
        fd = os.open(m.path / 'f', os.O_CREAT | os.O_WRONLY, 0o600)
        for _ in range(size_mib):
            assert os.write(fd, block) == len(block)
        os.fsync(fd)
        os.close(fd)
        wall = time.monotonic() - t0
        row = {'tree': str(tree), 'kind': kind, 'size_mib': size_mib, 'wall_s': round(wall, 3),
               'mib_s': round(size_mib / wall, 1), 'fuse_cpu_s': round(cpu(m.p.pid) - fuse0, 3),
               'efsd_cpu_s': round(sum(cpu(c.procs[i].pid) - d0[i] for i in (1, 2, 3)), 3),
               'uptime': Path('/proc/loadavg').read_text().strip()}
        assert (m.path / 'f').stat().st_size == size_mib << 20
        return row
    finally:
        c.stop_all()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--base', type=Path, required=True)
    ap.add_argument('--branch', type=Path, required=True)
    ap.add_argument('--work', type=Path, required=True, help='fresh /tmp/efs-u1k122-* directory')
    ap.add_argument('--out', type=Path, required=True, help='results .json, outside Git')
    ap.add_argument('--size-mib', type=int, default=1024)
    ap.add_argument('--reps', type=int, default=3)
    a = ap.parse_args()
    a.work.mkdir(exist_ok=False)
    rows = []
    for rep in range(a.reps):
        for kind in ('random', 'zero'):
            for name, tree in (('base', a.base), ('branch', a.branch)) if rep % 2 == 0 else \
                    (('branch', a.branch), ('base', a.base)):
                row = run_one(tree.resolve(), a.work, kind, a.size_mib, f'{name}-{kind}-{rep}')
                row.update(name=name, rep=rep)
                rows.append(row)
                print(json.dumps(row), flush=True)
    a.out.write_text(json.dumps(rows, indent=1) + '\n')


if __name__ == '__main__':
    main()
