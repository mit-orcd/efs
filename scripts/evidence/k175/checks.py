#!/usr/bin/env python3
"""Per-run checks of K175 captures. usage: checks.py RUNDIR... (each holds capture.txt). One line per run: view_rw
writer/reader waits and coordinator asks of 100 ms or more, retry-stop and "stat gave up" lines, held-view assertion
lines, apply sleeps of 200 ms or more, the longest apply sleep and the deepest L0 a compaction started from. Then the
totals, the most attempts any metadata RPC type used, and the stat_exhausted values seen on read-prof lines."""
import collections
import os
import re
import sys

total, most, exhausted = collections.Counter(), collections.Counter(), collections.Counter()
for d in sys.argv[1:]:
    c, sleep, l0 = collections.Counter(), 0, 0
    for line in open(os.path.join(d, 'capture.txt'), errors='replace'):
        if f := re.search(r'k175-(wrwait|rdwait|askwait) us=(\d+)', line):
            c[f[1]] += 1; most[f[1] + ' max_ms'] = max(most[f[1] + ' max_ms'], int(f[2]) // 1000)
        elif f := re.search(r'k175-lat type=(\d+) attempts=(\d+)', line):
            most['attempts type ' + f[1]] = max(most['attempts type ' + f[1]], int(f[2]))
        elif 'retry-stop' in line: c['retry-stop'] += 1
        elif 'k175-statbusy' in line: c['statbusy'] += 1
        elif 'coordinator asked inside' in line: c['assert'] += 1
        elif f := re.search(r'stat_exhausted=(\d+)', line): exhausted[f[1]] += 1
        elif f := re.search(r'kv-compact: start l0=(\d+)', line): l0 = max(l0, int(f[1]))
        if f := re.search(r'apply-sleep us=(\d+)', line):
            sleep = max(sleep, int(f[1])); c['apply>=200ms'] += int(f[1]) >= 200000
    total += c
    print(os.path.basename(d.rstrip('/')), {k: v for k, v in c.items() if v}, 'apply_sleep_max_ms', sleep // 1000,
          'max_l0', l0, flush=True)
print('runs', len(sys.argv) - 1, 'totals', {k: v for k, v in total.items() if v})
print('most', dict(sorted(most.items())))
print('stat_exhausted values (value: lines)', dict(exhausted))
