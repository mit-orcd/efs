#!/usr/bin/env python3
"""python3 ratios.py <out dir of run_rates_profile.sh>: per-round write() rate ratios of the series and the control
(a round is the runs with one number): non-root and uid 0, after over before, and non-root over uid 0 per build."""
import glob, json, statistics, sys

for series in ('series', 'control'):
    d = '%s/%s/rate' % (sys.argv[1], series)
    g = {}
    for p in glob.glob(d + '/rate-*.json'):
        _, build, who, n = p.rsplit('/', 1)[1][:-5].split('-')
        for c in json.load(open(p))['cells']:
            g[c['cell'], build, who, int(n)] = c['writes_per_s']
    print(series, len(g), 'cell runs')
    for cell in sorted({k[0] for k in g}):
        rounds = sorted({k[3] for k in g if k[0] == cell})
        for label, a, b in (('nonroot after/before', ('after', 'nonroot'), ('before', 'nonroot')),
                            ('root after/before', ('after', 'root'), ('before', 'root')),
                            ('after nonroot/root', ('after', 'nonroot'), ('after', 'root')),
                            ('before nonroot/root', ('before', 'nonroot'), ('before', 'root'))):
            va, vb = ([g[(cell, *k, i)] for i in rounds] for k in (a, b))
            r = [x / y for x, y in zip(va, vb)]
            print('  %-5s %-22s per-round median %.3f, below 1 in %d of %d; medians ratio %.3f; ranges %s' % (
                cell, label, statistics.median(r), sum(x < 1 for x in r), len(r),
                statistics.median(va) / statistics.median(vb),
                'disjoint' if max(va) < min(vb) or max(vb) < min(va) else 'overlap'))
