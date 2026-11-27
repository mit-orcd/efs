#!/usr/bin/env python3
"""Which members answered a run's LOOKUPs (share of each member's last read-prof lk= count; the count is cumulative) and the stat mount's work.
usage: layout.py RUNDIR..."""
import collections, os, re, sys
for d in sys.argv[1:]:
    lk = collections.Counter()
    for line in open(os.path.join(d, 'capture.txt'), errors='replace'):
        if m := re.match(r'evidence/(n\d)\.log:\S+ read-prof: .*?\blk=(\d+)/', line): lk[m[1]] = max(lk[m[1]], int(m[2]))
    stats = sorted(int(l.split()[2]) for l in open(os.path.join(d, 'sys.txt')) if l.split()[1].startswith('stat-'))
    total = sum(lk.values()) or 1
    served = [n for n, v in sorted(lk.items()) if v / total >= .05]
    print(os.path.basename(d.rstrip('/')), 'lookups on', '+'.join(served),
          ' '.join(f'{n}={v / total:.0%}' for n, v in sorted(lk.items())),
          'stats', len(stats), 'stat_p50_ms', round(stats[len(stats) // 2] / 1000, 1), 'stat_p99_ms', round(stats[int(len(stats) * .99)] / 1000, 1), flush=True)
