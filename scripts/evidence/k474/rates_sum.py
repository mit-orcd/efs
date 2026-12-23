#!/usr/bin/env python3
"""python3 rates_sum.py LOG: median and range of ops/s per mode, size and arm."""
import collections, statistics, sys
v = collections.defaultdict(list)
for line in open(sys.argv[1]):
    w = line.split()
    if line.startswith('== '):
        arm, mib = w[1], int(w[2])
    elif line.startswith('RATE '):
        v[(w[1], mib, arm)].append(float(dict(x.split('=') for x in w[2:])['ops_s']))
for mode, mib in sorted({k[:2] for k in v}):
    cells = {a: v.get((mode, mib, a), []) for a in ('head', 'base')}
    print(f'{mode:9} {mib:4} MiB ' + '  '.join(
        f'{a} {statistics.median(x):.0f} [{min(x):.0f}-{max(x):.0f}] n={len(x)}' for a, x in cells.items() if x))
