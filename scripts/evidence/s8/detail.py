#!/usr/bin/env python3
"""Post-hoc detail of the second S8 run; decides nothing (slopes.py decides).

    python3 detail.py RUN_DIR      (the copy holding run4hs4/ and run4hs4-extra/)

Prints the present rule's failing windows with the instance's age and any
overlap with W; slopes after each member's last leadership gain; each long
instance's H verdict had LEAK not needed the raw lower bound; and, from the
mapping samples, memory by class and the mounts' 98316 KiB mapping."""
import collections, json, statistics as st, sys
from pathlib import Path

import slopes as S

top = Path(sys.argv[1])
out, extra = top / 'run4hs4/out', top / 'run4hs4-extra'
series = S.load(out, extra / 'samples10.jsonl')
gains = S.leader_gains(out, extra / 'samples10.jsonl')
born = {pid.split('.')[0]: s[0][0] for (_, pid), s in series.items()}
t0 = min(born.values())

print('## Present-rule failures')
over, failed = set(), set()
for w in json.loads((out / 'plateau.json').read_text())['windows']:
    if w['verdict'] == 'NOTRUN':
        continue
    pts = S.from_ps(out / w['path'])[w['pid']]
    xs, ys = zip(*[(t, k / 1024) for t, k in pts if t >= pts[0][0] + 120])
    sxx = sum((x - st.mean(xs)) ** 2 for x in xs)
    limit = S.K * S.SIGMA * ((1 + S.RHO) / (1 - S.RHO)) ** .5 * 3600 / sxx ** .5
    key = (w['path'][10:13], w['role'])
    if st.linear_regression(xs, ys).slope * 3600 > limit:
        over.add(key)
    if w['verdict'] == 'FAIL':
        failed.add(key)
        start = int((out / w['path']).read_text().split(None, 1)[0])
        print(f"| {key[0]} | {key[1]} | run {(start - t0) / 60:.0f} min | age {(start - born[w['pid']]) / 60:.0f} min "
              f"| {w['growth_pct']:.1f} % |")
print(f'W over threshold {len(over)}, present-rule failures {len(failed)}, shared {len(over & failed)}')

print('\n## Long instances: after the last gain, and LEAK without the raw clause')
fmt = lambda f: f'{f[0]:+.1f} [{f[1]:+.1f}, {f[2]:+.1f}]'
for (role, pid), s in sorted(series.items()):
    life, b = s[-1][0] - s[0][0], S.blocks(s, s[0][0], 3600)
    if len(b) < S.LONG:
        continue
    c = S.per_thread(role)
    got = [g - s[0][0] for g in gains.get(role, ()) if 0 <= g - s[0][0] <= life]
    after = S.blocks(s, s[0][0], max(600, max(got, default=0) + 300))
    late = [g for g in got if g >= 3300]
    adj = lambda x: [(a, v - c * n) for a, v, n in x]
    cond = lambda x: S.fit(adj(x))[1] > S.LIMIT and S.fit(adj(x)[-12:])[0] > S.LIMIT
    rest = [x for x in b if not late or x[0] - 150 >= max(late) + 300]
    loose = 'no' if not cond(b) else 'LEAK' if len(rest) >= 6 and cond(rest) else f'UNRESOLVED; the {len(rest)} blocks after the gain, threads removed: {fmt(S.fit(adj(rest)))}'
    half = (S.fit([(a, v) for a, v, _ in b])[2] - S.fit([(a, v) for a, v, _ in b])[1]) / 2
    tail = (f'raw {fmt(S.fit([(a, v) for a, v, _ in after]))}, threads removed {fmt(S.fit(adj(after)))}'
            if len(after) >= 6 else 'too short')
    print(f"| {role} {pid.split('.')[0]} | blocks {len(b)} | raw half-width {half:.2f} "
          f"| last gain age {round(max(got) / 60) if got else '-'} | after it ({len(after)}): {tail} | no raw clause: {loose} |")

print('\n## Mapping samples: median of minutes 60-70 of age > last 10 minutes, MiB')
inst = collections.defaultdict(list)
for line in open(extra / 'mappings.jsonl'):
    r = json.loads(line)
    for k, p in r['p'].items():
        inst[(k.rsplit('/', 1)[-1], p['pid'])].append((r['t'], p))
for (name, pid), s in sorted(inst.items()):
    life = s[-1][0] - s[0][0]
    if name.startswith('mnt'):
        have = [p['sizes']['98316'] / 1024 for _, p in s if '98316' in p['sizes']]
        print(f'{name} {pid}: 98316 KiB mapping in {len(have)} of {len(s)} samples, resident '
              f'{min(have, default=0):.1f}..{max(have, default=0):.1f} MiB, last {have[-1] if have else 0:.1f}')
    if life < 7000:
        continue
    a = [p for t, p in s if 3600 <= t - s[0][0] < 4200]
    z = [p for t, p in s if t - s[0][0] >= life - 600]
    med = lambda g, k: st.median(p[k] for p in g) / 1024
    print(f'| {name} {pid} | ' + ' | '.join(f'{k} {med(a, k):.1f} > {med(z, k):.1f}'
          for k in ('rss', 'anon_rss', 'file_rss', 'stack_rss')) + ' |')
    if name.startswith('mnt'):
        for (_, p), (t, q) in zip(s, s[1:]):
            if q['rss'] - p['rss'] >= 3000 and t - s[0][0] > 3600:
                d = (q['sizes'].get('98316', 0) - p['sizes'].get('98316', 0)) / 1024
                print(f"  step at age {(t - s[0][0]) / 60:.0f} min: rss +{(q['rss'] - p['rss']) / 1024:.1f}, "
                      f'of it the 98316 KiB mapping +{d:.1f}')
