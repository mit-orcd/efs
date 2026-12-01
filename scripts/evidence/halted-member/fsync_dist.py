#!/usr/bin/env python3
"""fsync_dist.py OUTDIR...: the distribution of fsync() over halted_calls.py write_fsync runs.

One line per cell (transport, members, condition) and pass (1: the mount's first call in the stop, begun 1 s after it;
2: its second, 20 s after it): runs, min, median, 9th decile, max in seconds, errnos, and the longest run's directory.
A run that is not verdict RUN, or lacks the call, is counted as lost.
"""
import json, sys
from collections import Counter, defaultdict
from pathlib import Path

cells, lost = defaultdict(list), []
for top in sys.argv[1:]:
    for f in sorted(Path(top).glob('*/result.json')):
        r = json.loads(f.read_text())
        done = [c for c in r['calls'] if c['call'] == 'write_fsync' and 'parts' in c]
        if r['verdict'] != 'RUN' or len(done) != 2:
            lost.append('%s verdict=%s calls=%d %s' % (f.parent.name, r['verdict'], len(done), r.get('error', '')[:120]))
            continue
        for c in done:
            w, s = c['parts']
            err = ','.join(x['errno'] or ('' if x['ok'] else 'wrong') for x in (w, s) if x['errno'] or not x['ok'])
            cells[r['transport'], r['members'], r['cond'], c['pass']].append((s['s'], w['s'], err, f.parent.name))
for key in sorted(cells):
    v = sorted(cells[key])
    n = len(v)
    errs = Counter(e for _, _, e, _ in v if e)
    print('%s %d %s pass%d n=%d min=%.3f p50=%.3f p90=%.3f max=%.3f over7=%d write_max=%.3f errno=%s longest=%s'
          % (*key, n, v[0][0], v[(n - 1) // 2][0], v[(9 * n - 1) // 10][0], v[-1][0], sum(s > 7 for s, _, _, _ in v),
             max(w for _, w, _, _ in v), dict(errs) or 0, v[-1][3]))
print('lost %d' % len(lost))
print('\n'.join(lost))
