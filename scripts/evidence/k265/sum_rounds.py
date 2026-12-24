#!/usr/bin/env python3
"""Ten alternating pairs, per cell: medians, ranges, and in how many rounds the branch was higher or lower.
sum_rounds.py RUNS.jsonl... (cells.sh, gate.sh: "tree", "cell") or ARMS.jsonl (landing.sh: "build", "readers")."""
import json, statistics as st, sys

for path in sys.argv[1:]:
    cells = {}
    for r in map(json.loads, open(path)):
        if r['round'] == 0:  # gate.sh's warm pass
            continue
        tree = r.get('tree') or r['build'].split()[0].removeprefix('commit=')
        cells.setdefault(r.get('cell') or 'seq-r%d' % r['readers'], {}).setdefault(tree, {})[r['round']] = r
    for cell, trees in cells.items():
        # landing.sh names trees by commit and runs devel first in round 1; the others say "devel".
        base = 'devel' if 'devel' in trees else next(iter(trees))
        for f in ('gib_s', 'seq_gib_s', 'GiB_per_second'):
            if f not in trees[base][min(trees[base])]:
                continue
            a = {i: r[f] for i, r in trees[base].items()}
            for name in trees:
                if name == base:
                    continue
                b = {i: r[f] for i, r in trees[name].items()}
                both = a.keys() & b.keys()
                print('%s %s: %s %.4g (%.4g-%.4g), %s %.4g (%.4g-%.4g), %+.1f%%, higher %d lower %d of %d' % (
                    cell, f, base, st.median(a.values()), min(a.values()), max(a.values()),
                    name, st.median(b.values()), min(b.values()), max(b.values()),
                    100 * (st.median(b.values()) / st.median(a.values()) - 1),
                    sum(b[i] > a[i] for i in both), sum(b[i] < a[i] for i in both), len(both)))
