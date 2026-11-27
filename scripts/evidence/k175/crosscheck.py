#!/usr/bin/env python3
"""Cross-checks of observed K175 captures (plain or .gz). usage: crosscheck.py CAPTURE...
Per run: how many full writer waits (view_rw, 380 ms or more) overlap no full scan wait on the same member (a reader
the audit missed would show here); the terms each group's read lines carry from the first full wait on (the whole run
when there is none), which moves if an election happened even where its own line was dropped; each group's last
leader, and the member that logs the scan waits."""
import collections
import datetime
import gzip
import re
import sys

STAMP = re.compile(r'^evidence/(n\d)\.log:(20\d\d-\S+?)Z (.*)')
for path in sys.argv[1:]:
    waits = collections.defaultdict(list)
    terms, leader = [], {}
    for line in (gzip.open if path.endswith('.gz') else open)(path, 'rt', errors='replace'):
        m = STAMP.match(line)
        if not m: continue
        node, at, text = m[1], datetime.datetime.fromisoformat(m[2] + '+00:00').timestamp(), m[3]
        if f := re.match(r'k175-(scanwait|wrwait) us=(\d+)', text):
            if int(f[2]) >= 380000: waits[f[1], node].append((at - int(f[2]) / 1e6, at))
        elif f := re.search(r'raft: group=(\d+) became leader term=(\d+)', text):
            leader[f[1]] = (node, f[2])
        if (f := re.search(r'admitted-read-timeout group=(\d+) .*? term=(\d+) ', text)) or \
           (f := re.search(r'admitted-read-remote group=(\d+) .*? term=(\d+) ', text)):
            terms.append((at, f[1], f[2]))
    scans = [w for (k, _), v in waits.items() if k == 'scanwait' for w in v]
    first = min((a for a, _ in scans), default=0)
    writers = [(n, w) for (k, n), v in waits.items() if k == 'wrwait' for w in v]
    alone = sum(not any(a < w[1] and w[0] < b for a, b in waits.get(('scanwait', n), [])) for n, w in writers)
    seen = collections.defaultdict(set)
    for at, g, t in terms:
        if at >= first: seen[g].add(int(t))
    print(path.split('/')[-2], 'full_wrwait', len(writers), 'without_scanwait', alone,
          'terms', {g: sorted(v) for g, v in sorted(seen.items())}, 'read_lines', sum(at >= first for at, _, _ in terms),
          'last_leader', {g: f'{n} t{t}' for g, (n, t) in sorted(leader.items())},
          'scanwaits_by_member', {n: len(v) for (k, n), v in sorted(waits.items()) if k == 'scanwait'})
