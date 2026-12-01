#!/usr/bin/env python3
"""fsync_stale.py [-v] RUNDIR...: whose upload refusals held a slow fsync(), over halted_calls.py write_fsync runs.

Needs EFS_PUT_TICKET_DBG=1 (the "put-upload status" lines); the pre-stop and in-stop targets also need trace_forward.py
lines. A run is slow when its first fsync() took more than SLOW s. For each member that refused an upload between the
stop and that return, per group: how often, whether its log says it retired its replica of that group, the members its
refused (NOT_PRIMARY) ticket status forwards went to before the stop, and the members its failed ones went to after it.
-v prints a line per slow run; the totals follow.
"""
import json, re, sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

SLOW = 7.1
verbose = '-v' in sys.argv
STAMP = re.compile(r'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d+)Z (.*)')
total = Counter()
cells = Counter()

for run in map(Path, (a for a in sys.argv[1:] if a != '-v')):
    if not (run / 'result.json').is_file():
        continue
    r = json.loads((run / 'result.json').read_text())
    stop, h = r['stop_wall'], r['halted']
    call = [c for c in r['calls'] if c['pass'] == 1][0]
    secs = call['parts'][1]['s']
    done = call['wall_start'] - stop + sum(p['s'] for p in call['parts'])
    cell = '%s:%s' % (r['members'], r['cond'])
    total['runs'] += 1
    cells[cell, 'runs'] += 1
    if secs <= SLOW:
        continue
    total['slow'] += 1
    cells[cell, 'slow'] += 1
    found = []
    for f in sorted(run.glob('n*.log')):
        mem = int(f.stem[1:])
        if mem == h:
            continue
        retired, refused, before, after = set(), Counter(), {}, {}
        for line in f.read_text(errors='replace').splitlines():
            m = STAMP.match(line)
            if not m:
                continue
            t = datetime.fromisoformat(m.group(1)).replace(tzinfo=timezone.utc).timestamp() - stop
            s = m.group(2)
            x = re.match(r'raft-host: group (\d+) replica retired', s)
            if x:
                retired.add(x.group(1))
            x = re.match(r'put-upload status rc=-13 hint=-?\d+ group=(\d+)', s)
            if x and 0 <= t <= done:
                refused[x.group(1)] += 1
            x = re.match(r'raft-host: forward-any cmd=40 sub=\d+ group=(\d+) to=(\d+) ms=\d+ rc=(-?\d+) reply=(-?\d+)', s)
            if x:
                g, to, rc, reply = x.group(1), int(x.group(2)) + 1, int(x.group(3)), int(x.group(4))
                if t < 0 and rc == 0 and reply == -15:
                    before.setdefault(g, Counter())[to] += 1
                elif 0 <= t <= done and rc != 0:
                    after.setdefault(g, Counter())[to] += 1
        for g, n in refused.items():
            found.append((mem, g, n, g in retired, dict(before.get(g, {})), dict(after.get(g, {}))))
    if not found:
        total['slow, no refusal'] += 1
        cells[cell, 'slow, no refusal'] += 1
    elif all(x[3] for x in found):
        total['slow, refusals only by retired replicas'] += 1
        cells[cell, 'refusals by retired'] += 1
    else:
        total['slow, a refusal by a member not retired'] += 1
        cells[cell, 'refusals by other'] += 1
    for mem, g, n, ret, b, a in found:
        total['refusing member-groups'] += 1
        total['refusing member-groups with a retired replica'] += ret
        if a:
            total['failed forwards: member-groups'] += 1
            total['failed forwards went only to the halted member'] += set(a) == {h}
        if b:
            total['pre-stop NOT_PRIMARY: member-groups'] += 1
            total['pre-stop NOT_PRIMARY targets include the halted member'] += h in b
    if verbose:
        print('%-18s fsync=%.3f halted=%d %s' % (run.name, secs, h, ' '.join(
            'm%d:g%s refused=%d retired=%s before=%s after=%s' % (mem, g, n, 'y' if ret else 'n', b or '-', a or '-')
            for mem, g, n, ret, b, a in found) or 'no refusal'))
for k, v in total.items():
    print('%s: %d' % (k, v))
for cell in sorted({c for c, _ in cells}):
    print(cell, ' '.join('%s=%d' % (k, v) for (c, k), v in sorted(cells.items()) if c == cell))
