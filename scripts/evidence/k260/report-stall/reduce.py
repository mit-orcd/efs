#!/usr/bin/env python3
"""reduce.py OUT   joins slow.txt (write() start us, duration us) with the client log's `rstall` lines (all in
CLOCK_MONOTONIC us). Prints REPORT sizes and hold times, and for the slow write() calls what each waited for."""
import re, sys, collections
from pathlib import Path
out = Path(sys.argv[1])
reps, waits, gates, pfl, bounce = {}, [], [], [], []
for l in (out / 'client.log').read_text(errors='replace').splitlines():
    if ' rstall ' not in l:
        continue
    kv = dict(re.findall(r'(\w+)=(\S+)', l))
    k = l.split(' rstall ')[1].split()[0]
    if k == 'rep':
        i = int(kv['id']); r = reps.setdefault(i, dict(id=i, sync=int(kv['sync']), recs=0, hold=0, end=0, n=0))
        r['recs'] = max(r['recs'], int(kv['recs'])); r['hold'] = int(kv['hold_us']); r['end'] = int(kv['end_us']); r['n'] += 1
        r['sync'] = int(kv['sync'])
    elif k == 'slotwait':
        waits.append(dict(end=int(kv['end_us']), us=int(kv['us']), holder=int(kv['holder']), hs=int(kv['holder_sync'])))
    elif k == 'gate':
        gates.append(dict(end=int(kv['end_us']), us=int(kv['us'])))
    elif k == 'pflush':
        pfl.append(dict(end=int(kv['end_us']), us=int(kv['us']), rc=int(kv['rc'])))
    elif k == 'bounce':
        bounce.append(kv['why'])
R = sorted(reps.values(), key=lambda r: r['id'])
tot = sum(r['recs'] for r in R); hold = sum(r['hold'] for r in R)
print(f"REPORTs={len(R)} records={tot} hold_s={hold/1e6:.2f} sync={sum(r['sync'] for r in R)} async={sum(1-r['sync'] for r in R)} bounced_tries={len(bounce)} {collections.Counter(bounce)}")
for lo, hi in ((0, 1), (1, 64), (64, 256), (256, 1024), (1024, 10**9)):
    s = [r for r in R if lo <= r['recs'] < hi]
    print(f"  recs [{lo},{hi}): n={len(s)} records={sum(r['recs'] for r in s)} hold_s={sum(r['hold'] for r in s)/1e6:.2f} sync={sum(r['sync'] for r in s)} mean_hold_ms={(sum(r['hold'] for r in s)/max(1,len(s)))/1e3:.1f}")
print("largest 8:", [(r['id'], r['sync'], r['recs'], r['hold'] // 1000) for r in sorted(R, key=lambda r: -r['recs'])[:8]])
slow = [tuple(map(int, l.split())) for l in (out / 'slow.txt').read_text().splitlines()]
tot_slow = sum(d for _, d in slow)
cat = collections.Counter(); catn = collections.Counter(); tie = collections.Counter()
for s, d in slow:
    e = s + d
    g = [x for x in gates if s <= x['end'] <= e + 2000]
    w = [x for x in waits if s <= x['end'] <= e + 2000]
    if g:
        # the gate wait: which REPORT ended just before the gate ended
        x = max(g, key=lambda x: x['us'])
        prev = [r for r in R if r['end'] <= x['end'] + 2000]
        last = prev[-1] if prev else None
        key = 'gate' + (f" (last REPORT end before wake: {'sync' if last and last['sync'] else 'async'}, recs>=500)" if last and last['recs'] >= 500 else ' (small/none)')
    elif w:
        x = max(w, key=lambda x: x['us']); h = reps.get(x['holder'])
        key = 'slot, holder ' + ('sync' if x['hs'] == 1 else 'async') + (' recs>=500' if h and h['recs'] >= 500 else ' small')
    else:
        key = 'no probe wait (FUSE, copy or scheduling)'
    cat[key] += d; catn[key] += 1
print(f"slow write() calls={len(slow)} total_s={tot_slow/1e6:.2f}")
for k, v in cat.most_common():
    print(f"  {k}: n={catn[k]} s={v/1e6:.2f} ({100*v/max(1,tot_slow):.0f}%)")
print(f"gate waits >=1ms: n={len(gates)} s={sum(g['us'] for g in gates)/1e6:.2f}; slot waits >=1ms: n={len(waits)} s={sum(w['us'] for w in waits)/1e6:.2f}; pressure flush calls={len(pfl)}")
