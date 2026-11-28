#!/usr/bin/env python3
"""K171: stalls, call tail and shared transaction ids per tree, from a stall_series.sh run.

  python3 scripts/evidence/k171/stall_table.py <logs>/<series> [client output prefix, default <series>]

The series directory holds summary.txt; the client outputs (with the txid-census lines, in runs made with
the driver that prints them) are in ../mount. A STALL is a failed run; the tail figures use passing runs only.
"""
import collections, re, statistics, sys
from pathlib import Path

series = Path(sys.argv[1])
prefix = sys.argv[2] if len(sys.argv) > 2 else series.name
runs = collections.defaultdict(list)
for line in (series / 'summary.txt').read_text().splitlines():
    src, number, state = line.split()[:3]
    out = series.parent / 'mount' / f'{prefix}-{src}-{number}.out'
    census = re.search(r'txid-census: ids (\d+); shared (\d+) .*?prune pages (\d+); '
                       r'most records under one \(id, shard\) (\d+);.*?under 100 ns apart (\d+)',
                       out.read_text(errors='replace') if out.exists() else '')
    tail = re.search(r'records (\d+);.*slow calls \(>2 s\) (\d+) longest call ([\d.]+) s', line)
    runs[src].append((number, state, tail and tuple(map(float, tail.groups())),
                      census and tuple(map(int, census.groups()))))


def spread(values):
    return f'median {statistics.median(values):g} max {max(values):g}' if values else 'none'


for src, rows in sorted(runs.items()):
    stalled = [r[0] for r in rows if r[1] != 'ok']
    tails = [r[2] for r in rows if r[1] == 'ok' and r[2]]
    seen = [r[3] for r in rows if r[3]]
    print(f'{src}: runs {len(rows)}, stalls {len(stalled)}' + (f' (runs {", ".join(stalled)})' if stalled else ''))
    print(f'  passing runs with figures {len(tails)}: records {spread([t[0] for t in tails])}; '
          f'calls over 2 s {spread([t[1] for t in tails])}; longest call s {spread([t[2] for t in tails])}')
    if seen:
        ids, shared, pages, _, close = (sum(c[i] for c in seen) for i in range(5))
        print(f'  census in {len(seen)} runs: ids {ids}; runs with a shared id {sum(c[1] > 0 for c in seen)}, '
              f'shared ids {shared}; most records under one (id, shard) {max(c[3] for c in seen)} (RESOLVE: 48 items, up to 3 per record); '
              f'ids under 100 ns apart {close}; prune pages {pages}')
