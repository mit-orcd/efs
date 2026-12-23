#!/usr/bin/env python3
"""python3 rates_sum.py LOG: median and range of ops/s and of the fsync() seconds per mode, size and arm."""
import collections, statistics, sys
v = collections.defaultdict(list)
for line in open(sys.argv[1]):
    w = line.split()
    if line.startswith('== '):
        arm, mib = w[1], int(w[2])
    elif line.startswith('RATE '):
        f = dict(x.split('=') for x in w[2:])
        v[(w[1], mib, arm)].append((float(f['ops_s']), float(f['fsync_s'])))
for mode, mib in sorted({k[:2] for k in v}):
    cells = {a: v[(mode, mib, a)] for a in sorted({k[2] for k in v}) if (mode, mib, a) in v}
    print(f'{mode:9} {mib:4} MiB ' + '  '.join(
        f'{a} {statistics.median(o):.0f} [{min(o):.0f}-{max(o):.0f}] fsync {statistics.median(f):.3f} [{min(f):.3f}-{max(f):.3f}] n={len(o)}'
        for a, x in cells.items() for o, f in [tuple(zip(*x))]))
