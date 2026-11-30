#!/usr/bin/env python3
"""For every stale round of 2 s or more in the loaded runs: did a member log a partial receipt or a finisher abort
between the round's start (less 0.5 s) and its end?   rerun_slow.py LOGDIR CLUSTERLOGS
CLUSTERLOGS = the kept efs-k208-*/k208/ member and mount logs, unpacked."""
import collections, glob, re, sys
from datetime import datetime
R, X = sys.argv[1], sys.argv[2]
ts = lambda s: datetime.fromisoformat(s.replace('Z', '+00:00')).timestamp()
for tree in ('k208m', 'k208d'):
    c = collections.Counter()
    for f in sorted(glob.glob(f'{R}/load-{tree}-*.log')):
        m = re.search(r'logs kept in \S*/(efs-k208-\w+)', open(f).read())
        if not m:
            continue
        d = f'{X}/{m[1]}/k208'
        srv = [(ts(l.split()[0]), l) for n in (1, 2, 3) for l in open(f'{d}/n{n}.log', errors='replace') if re.match(r'\d{4}-\d\d-\d\dT', l)]
        for l in open(f'{d}/a.log', errors='replace'):
            r = re.search(r'^(\S+) report-stale: .*pull_ms=(\d+) replay_ms=(\d+)', l)
            if not r or int(r[2]) < 2000:
                continue
            end = ts(r[1]); start = end - (int(r[2]) + int(r[3])) / 1000
            near = ' '.join(x for t, x in srv if start - 0.5 <= t <= end)
            c.update(rounds=1, partial='outcome=partial' in near, finisher_abort='abort' in near,
                     either=('outcome=partial' in near or 'abort' in near))
    print(tree, dict(c))
