#!/usr/bin/env python3
"""k96-strace-sum.py STRACE_FILES...: sync calls of the members by system call and file class (count, summed seconds)."""
import collections, re, sys
rows = collections.defaultdict(lambda: [0, 0.0])
pending = {}
for f in sys.argv[1:]:
    for line in open(f, errors='replace'):
        pid, rest = line.split(None, 1)
        m = re.match(r'(\w+)\(\d+<([^>]*)>', rest)
        if m and '<unfinished' in rest:
            pending[(f, pid)] = m.groups()
            continue
        r = re.match(r'<\.\.\. (\w+) resumed.*<([\d.]+)>\s*$', rest)
        if r and (f, pid) in pending:
            call, path = pending.pop((f, pid))
            secs = float(r.group(2))
        else:
            t = re.search(r'<([\d.]+)>\s*$', rest)
            if not (m and t):
                continue
            call, path = m.groups()
            secs = float(t.group(1))
        p = re.sub(r'^.*?/efs-k96-[^/]+/(?:[^/]*/)?n\d/', '', path)
        p = re.sub(r'[0-9a-f]{4,}', 'H', p)
        p = re.sub(r'\d+', 'N', p)
        rows[(call, p)][0] += 1
        rows[(call, p)][1] += secs
tot = [sum(v[i] for v in rows.values()) for i in (0, 1)]
print('total sync calls %d, summed %.1f s' % tuple(tot))
for (call, p), (n, s) in sorted(rows.items(), key=lambda x: -x[1][1])[:25]:
    print('%7d  %8.2f s  %6.2f ms  %-16s %s' % (n, s, 1000 * s / n, call, p))
