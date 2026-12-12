#!/usr/bin/env python3
"""K345: where the seconds of one late stat() go, from scripts/evidence/k329/timeline.py output of each run.
Usage: phases.py TREE OUTDIR RUNS...   (prints one line per run, then the sums over the late runs)"""
import re, subprocess, sys
tree, out = sys.argv[1], sys.argv[2]
tot, late = {}, 0
for n in sys.argv[3:]:
    t = subprocess.run(['python3', f'{tree}/scripts/evidence/k329/timeline.py', f'{out}/{n}.out'],
                       capture_output=True, text=True, cwd=tree).stdout.split('\n')
    m = re.match(r'STAT \S+ ([\d.]+)', t[0])
    if not m or float(m[1]) <= 5:
        continue
    late += 1
    total = float(m[1])
    ev = [(float(l.split()[0]), l) for l in t[1:] if re.match(r'\s+\d+\.\d ', l)]
    first = lambda pat: next((x for x, l in ev if re.search(pat, l)), None)
    deq = first(r'k329 dequeue')
    legs = [(float(re.search(r'ms=(\d+)', l)[1]) / 1000, 'mirror' in l) for _, l in ev if 'k345 leg' in l]
    nleg = len(legs)
    leg_s = sum(x for x, _ in legs)
    sync_ok = sum(1 for _, l in ev if 'k345 leg op=sync' in l and 'rc=0' in l)
    ph = {'total': total, 'queue_to_dequeue': deq or 0, 'legs_s': leg_s, 'legs': nleg, 'sync_ok': sync_ok}
    print(n, ' '.join(f'{k}={v:.1f}' if isinstance(v, float) else f'{k}={v}' for k, v in ph.items()))
    for k, v in ph.items():
        tot[k] = tot.get(k, 0) + v
print('late runs', late, ' '.join(f'{k}={v / max(late, 1):.1f}' for k, v in tot.items()), '(means)')
