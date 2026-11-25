#!/usr/bin/env python3
"""K134: summarise the `R2LAD` lines (ladder_patch.py) of mount logs: per RPC type and answer, the number of sleeps, the
milliseconds slept in all, and the highest attempt reached. usage: ladder_summary.py MOUNT_LOG..."""
import collections, re, sys

for path in sys.argv[1:]:
    c = collections.defaultdict(lambda: [0, 0.0, 0])
    for l in open(path, errors='replace'):
        if 'R2LAD' not in l:
            continue
        k = dict(re.findall(r'(\w+)=(-?\w+)', l))
        v = c[(int(k['type']), int(k['status']))]
        v[0] += 1
        v[1] += int(k['us']) / 1000
        v[2] = max(v[2], int(k['attempt']))
    print(path, {'type%d/status%d' % key: 'n=%d slept_ms=%.0f max_attempt=%d' % tuple(v) for key, v in sorted(c.items())})
