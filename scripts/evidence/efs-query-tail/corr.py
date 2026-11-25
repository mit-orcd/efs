#!/usr/bin/env python3
"""Counts for one run_d3.sh result directory (host python 3.9).
usage: corr.py RUNDIR
Prints: queries, queries over 1 s, max; server `q1-query:` events (table-full refusals, lease expiries, closes);
client `q1-client:` events; how many queries over 1 s contain a table-full refusal in their start..end window."""
import glob, re, sys
d = sys.argv[1]
q = [l.split() for l in open(d + '/qlog.txt')]
slow = [(float(x[0]) - float(x[1]), float(x[0])) for x in q if float(x[1]) >= 1.0]
ev, count = [], {}
for p in glob.glob(d + '/out/loopback/efsd-n*.log'):
    for l in open(p, errors='replace'):
        m = re.search(r'q1-query: (\S+)', l)
        if not m:
            continue
        count[m.group(1)] = count.get(m.group(1), 0) + 1
        if m.group(1) in ('acquire-table-full', 'acquire-busy-session'):
            t = re.match(r'\d+-\d+-\d+T(\d+):(\d+):(\d+\.\d+)Z', l)
            ev.append(int(t.group(1)) * 3600 + int(t.group(2)) * 60 + float(t.group(3)))
cl = {}
for p in glob.glob(d + '/out/loopback/efs-fuse-mnt-*.log'):
    for l in open(p, errors='replace'):
        m = re.search(r'q1-client: (\S+)( close=\d)?', l)
        if m:
            k = m.group(1) + (m.group(2) or '')
            cl[k] = cl.get(k, 0) + 1
day = (slow[0][0] - slow[0][0] % 86400) if slow else 0
ev = sorted(day + e for e in ev)
inside = [(s, t) for s, t in slow if any(s - .05 <= e <= t + .05 for e in ev)]
print(f'queries {len(q)}, over 1 s {len(slow)}, max {max(float(x[1]) for x in q):.3f} s')
print('server', dict(sorted(count.items())))
print('client', dict(sorted(cl.items())))
print(f'queries over 1 s with a refusal inside their window: {len(inside)} of {len(slow)}')
