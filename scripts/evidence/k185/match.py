#!/usr/bin/env python3
"""match.py RUN.out B.log: what B's trace shows for the BAD race reads the run printed, and for the whole log.

Per printed BAD read: a read request (R line) of that inode, inside the read's time, that took a size longer than the
new version, adopted at content epoch S (last A line before the request; 0 = a reply that carries none, or never
truncated). Lines of the same thread up to its next R line are that request's: "masked" = it mapped a chunk with view
epoch > S whose base is cut below a full chunk (or no row); "later" = no such line of its own, but some reply had noted
an epoch > S for the inode by the end of the read (the entry changed between the mapping step and the fetch).
Whole log: A lines with a file's old size after an adopt of another size at an epoch above 0 (a late old reply), and A
lines with the old size and an epoch above 0 (size and epoch from two moments)."""
import re
import sys
from collections import Counter

SIZES = {'1chunk': (100000, 35114), 's6': (198604, 35114), 'over512k': (600000, 250000), 'over1m': (1300000, 290000)}
CS = 131072
by, total = {}, Counter()
for line in open(sys.argv[2], errors='replace'):
    m = re.search(r'K185 (\S+) (t\w+) (\w) ino=(\d+) (.*)', line)
    if m:
        by.setdefault(m[4], []).append((float(m[1]), m[2], m[3], dict(x.split('=') for x in m[5].split())))
for line in open(sys.argv[1]):
    m = re.match(r'race r-(\w+)-(\w+) t=([\d.]+) until=([\d.]+) ino=(\d+) (.* BAD):', line)
    if not m:
        continue
    new, t0, t1, ino = SIZES[m[1]][1], float(m[3]), float(m[4]), m[5]
    size_epoch, noted, open_req, reqs = 0, 0, {}, []
    for t, th, k, f in by.get(ino, []):
        if t > t1:
            break
        if k == 'A':
            size_epoch = int(f['rpc_epoch'])
        elif k == 'E':
            noted = max(noted, int(f['epoch']))
        elif k == 'R':
            open_req.pop(th, None)
            if t >= t0 and int(f['row_size']) > new:
                open_req[th] = {'epoch': size_epoch, 'masked': []}
                reqs.append(open_req[th])
        elif k == 'C' and th in open_req:
            r = open_req[th]
            if f['row'] == '0' or (int(f['view_epoch']) > r['epoch'] and 0 <= int(f['visible']) < CS):
                r['masked'].append((int(f['ci']), int(f['row']), int(f['visible']), int(f['view_epoch'])))
    own = [r for r in reqs if r['masked'] and any(x[3] > r['epoch'] or noted > r['epoch'] for x in r['masked'])]
    later = [r for r in reqs if noted > r['epoch']]
    verdict = 'masked' if own else 'later' if later else 'unexplained'
    total[f'bad printed: {verdict}'] += 1
    first = own[0] if own else later[0] if later else None
    print(f'{m[1]}-{m[2]} ino={ino}: {verdict}'
          + (f'; request size epoch {first["epoch"]}, noted {noted}, chunks {first["masked"][:3]}' if first else ''))
for ino, rows in by.items():
    shrunk = False   # a size that is not an old one was adopted at an epoch above 0
    old_sizes = {s0 for s0, _ in SIZES.values()}
    for t, th, k, f in rows:
        total[f'lines {k}'] += 1
        if k != 'A':
            continue
        size, epoch = int(f['rpc_size']), int(f['rpc_epoch'])
        if size in old_sizes and epoch > 0:
            total['A old size with epoch > 0'] += 1
        if shrunk and size in old_sizes:
            total['A old size after another size at epoch > 0'] += 1
        shrunk = shrunk or (epoch > 0 and size not in old_sizes)
for k in ('A old size with epoch > 0', 'A old size after another size at epoch > 0'):
    total[k] += 0
for k, n in sorted(total.items()):
    print(n, k)
