#!/usr/bin/env python3
"""K204: per run and per tree counts of the series ab_ebusy.sh wrote, with the two-sided Fisher p values.

Reads <tree>-runN.log (trees a and b, N 1 to 24) under the directory R below; run it where the series ran.
"""
import glob, math, os, re
R = os.environ.get('R', '/tmp/efs-k204-11') + '/log/series'
res = {}
for t in 'ab':
    rows = []
    for i in range(1, 25):
        try:
            s = open(f'{R}/{t}-run{i}.log', errors='replace').read()
        except FileNotFoundError:
            continue
        m = re.search(r'^ran ([\d.]+) s; (\d+) fsync\(\) 0, (\d+) shrinks.*stuck lines (\d+)', s, re.M)
        if not m:
            print(t, i, 'NO ran LINE')
            continue
        calls = {k: int(n) for n, k in re.findall(r'^ +(\d+) x (\S+: \S+)', s, re.M)}
        row = (i, float(m[1]), int(m[2]), int(m[3]), calls.get('ftruncate(): EBUSY', 0), calls.get('fsync(): EIO', 0), int(m[4]), calls)
        rows.append(row)
        extra = {k: v for k, v in calls.items() if k not in ('ftruncate(): EBUSY', 'fsync(): EIO')}
        print(t, i, f's={row[1]} fsync0={row[2]} shrinks={row[3]} EBUSY={row[4]} EIO={row[5]} stuck={row[6]}', extra or '')
    res[t] = rows
def fisher(a, n, b, m):
    k, N = a + b, n + m
    p = lambda x: math.comb(n, x) * math.comb(m, k - x) / math.comb(N, k)
    obs = p(a)
    return sum(p(x) for x in range(max(0, k - m), min(k, n) + 1) if p(x) <= obs * (1 + 1e-9))
for t, rows in res.items():
    print(f'TOTAL {t}: runs {len(rows)}, with EBUSY {sum(r[4] > 0 for r in rows)}, EBUSY calls {sum(r[4] for r in rows)}, shrinks 0 {sum(r[3] for r in rows)}, '
          f'runs with <100 shrinks {sum(r[3] < 100 for r in rows)}, with EIO {sum(r[5] > 0 for r in rows)} (calls {sum(r[5] for r in rows)}), fsync0 {sum(r[2] for r in rows)}, stuck runs {sum(r[6] > 0 for r in rows)}')
for t, rows in res.items(): # the lines stress.py prints about recovery drives, where the tree's copy has them
    drive = {}
    for r in rows:
        s = open(f'{R}/{t}-run{r[0]}.log', errors='replace').read()
        for k, n in re.findall(r"'(\w+)': (\d+)", ''.join(re.findall(r'^recovery drives .*$', s, re.M))):
            drive[k] = drive.get(k, 0) + int(n)
    if drive:
        print(f'DRIVES {t}: {drive}')
a, b = res['a'], res['b']
print('Fisher two-sided p (runs with EBUSY):', fisher(sum(r[4] > 0 for r in a), len(a), sum(r[4] > 0 for r in b), len(b)))
print('Fisher two-sided p (runs with <100 shrinks):', fisher(sum(r[3] < 100 for r in a), len(a), sum(r[3] < 100 for r in b), len(b)))
