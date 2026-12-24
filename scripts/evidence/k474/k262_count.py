#!/usr/bin/env python3
"""Counts one K262 timed run whose reader logs every read ("X t0 t1 off vmin vmax", k262_every_read.sed).

usage: k262_count.py WORK_DIR
torn      a read showing two versions
outdated  a read showing a version older than one whose fsync() of its region set returned before the read began
overlap   reads whose window overlaps a pwrite() of their region
"""
import sys
from pathlib import Path

work = Path(sys.argv[1])
writes, synced = {}, []
for x in (l.split() for l in open(work / 'writer.out')):
    if x and x[0] == 'W':
        writes.setdefault(int(x[2]), []).append((int(x[3]), int(x[4])))
    elif x and x[0] == 'F' and x[4] == 'ok':
        synced.append((int(x[3]), int(x[1])))
synced.sort()
n = {'reads': 0, 'torn': 0, 'outdated': 0, 'overlap': 0, 'torn_overlap': 0, 'outdated_overlap': 0}
for f in sorted(work.glob('reader-*.out')):
    for x in (l.split() for l in open(f)):
        if not x or x[0] != 'X':
            continue
        t0, t1, off, lo, hi = map(int, x[1:6])
        over = any(a < t1 and b > t0 for a, b in writes.get(off >> 20, ()))
        done = max((v for t, v in synced if t < t0), default=0)
        n['reads'] += 1
        n['overlap'] += over
        for key, bad in (('torn', lo != hi), ('outdated', lo < done)):
            n[key] += bad
            n[key + '_overlap'] += bad and over
print(' '.join(f'{k}={v}' for k, v in n.items()))
