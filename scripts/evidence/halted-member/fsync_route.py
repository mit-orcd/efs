#!/usr/bin/env python3
"""fsync_route.py RUNDIR...: how each member chose the stopped member for its failed PUT ticket status forwards.

Needs trace_fsync.py's "k204 pick" lines (the second traced set) and trace_forward.py lines (EFS_K205_ALL_FORWARD=1).
A forward to the stopped member between the stop and the first fsync() return that failed is "picked" when
host_pick_peer chose that member at its start (a "k204 pick ... best=" line for the group within 4 ms before it),
else "preferred": the caller passed a member and host_pick_peer, which avoids members with a missed heartbeat, was
not asked. Counted per member, with whether its log says it retired its replica of group 2.
"""
import json, re, sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

STAMP = re.compile(r'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d+)Z (.*)')
total = Counter()
for run in map(Path, sys.argv[1:]):
    if not (run / 'result.json').is_file():
        continue
    r = json.loads((run / 'result.json').read_text())
    stop, h = r['stop_wall'], r['halted']
    call = [c for c in r['calls'] if c['pass'] == 1][0]
    done = call['wall_start'] - stop + sum(p['s'] for p in call['parts'])
    for f in sorted(run.glob('n*.log')):
        mem = int(f.stem[1:])
        if mem == h:
            continue
        rows = [(datetime.fromisoformat(m.group(1)).replace(tzinfo=timezone.utc).timestamp() - stop, m.group(2))
                for m in map(STAMP.match, f.read_text(errors='replace').splitlines()) if m]
        picks = [(t, x.group(1), int(x.group(2))) for t, s in rows for x in [re.match(r'k204 pick group=(\d+) .*best=(-?\d+)', s)] if x]
        retired = any(s.startswith('raft-host: group 2 replica retired') for _, s in rows)
        for t, s in rows:
            m = re.match(r'raft-host: forward-any cmd=40 sub=\d+ group=(\d+) to=(\d+) ms=(\d+) rc=(-?\d+)', s)
            if not m or not 0 <= t <= done or int(m.group(2)) != h - 1 or int(m.group(4)) == 0:
                continue
            start = t - int(m.group(3)) / 1000
            hit = any(g == m.group(1) and b == h - 1 and start - 0.004 <= pt <= start + 0.002 for pt, g, b in picks)
            total['member %d (%s): %s' % (mem, 'retired replica' if retired else 'not retired', 'picked' if hit else 'preferred')] += 1
for k, v in sorted(total.items()):
    print('%s: %d' % (k, v))
