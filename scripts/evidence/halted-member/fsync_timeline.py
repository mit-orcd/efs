#!/usr/bin/env python3
"""fsync_timeline.py RUNDIR [REGEX]: one halted_calls.py write_fsync run (traced: trace_fsync.py) as one timeline.

Prints the mount's and the members' lines that bear on pass 1, merged by their stamps, from the stop to 0.1 s after
the fsync() returned. First column: seconds after the SIGSTOP. A line is stamped when it is written, so a line with
ms= ends a step that began that much earlier. REGEX replaces the default line filter.
"""
import json, re, sys
from datetime import datetime, timezone
from pathlib import Path

run = Path(sys.argv[1])
keep = re.compile(sys.argv[2] if len(sys.argv) > 2 else
                  r'k204 |forward-(any cmd=(9|39|40) |any rpc|cut|slow)|node-waiter-cut|inode-rpc|placing again|'
                  r'heartbeat: node|marked down|put-ticket: |put-upload (status|refused)|fsync|prevote|became leader|'
                  r'node-dial|declaration|data-commit')
r = json.loads((run / 'result.json').read_text())
stop = r['stop_wall']
call = [c for c in r['calls'] if c['pass'] == 1][0]
start = call['wall_start'] - stop
end = start + sum(p['s'] for p in call['parts']) + 0.1
print('%s halted=%d cond=%s members=%d start=%.3f write=%.3f fsync=%.3f'
      % (run.name, r['halted'], r['cond'], r['members'], start, call['parts'][0]['s'], call['parts'][1]['s']))
rows = []
for f in sorted(run.glob('n*.log')) + sorted(run.glob('m-*.log')):
    for line in f.read_text(errors='replace').splitlines():
        m = re.match(r'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d+)Z (.*)', line)
        if not m or not keep.search(m.group(2)):
            continue
        t = datetime.fromisoformat(m.group(1)).replace(tzinfo=timezone.utc).timestamp() - stop
        if 0 <= t <= end:
            rows.append((t, f.stem, m.group(2)))
for t, who, text in sorted(rows, key=lambda x: x[0]):
    print('%7.3f %-14s %s' % (t, who, text[:200]))
