#!/usr/bin/env python3
"""ftruncate_dist.py OUTDIR...: the distribution of ftruncate() over halted_calls.py ftruncate runs.

One line per cell (members, condition), first call after the stop (begun 1 s after it): runs, min, median, 9th decile,
max in seconds, runs of 7 s or more, runs of 8 s or more, errnos, and the longest run's directory.
"""
import json, sys
from collections import Counter, defaultdict
from pathlib import Path

cells = defaultdict(list)
for top in sys.argv[1:]:
    for f in sorted(Path(top).glob('*/result.json')):
        r = json.loads(f.read_text())
        for c in r['calls']:
            if c['call'] == 'ftruncate' and c['pass'] == 1:
                p = c['parts'][0]
                cells[r['members'], r['cond']].append((p['s'], p['errno'], f.parent.name))
for key in sorted(cells):
    v = sorted(cells[key])
    n = len(v)
    s = [x[0] for x in v]
    errs = Counter(e for _, e, _ in v if e)
    print('%d %s n=%d min=%.2f p50=%.2f p90=%.2f max=%.2f over7=%d over8=%d errno=%s longest=%s'
          % (*key, n, s[0], s[(n - 1) // 2], s[(9 * n - 1) // 10], s[-1], sum(x >= 7 for x in s), sum(x >= 8 for x in s),
             dict(errs) or 0, v[-1][2]))
