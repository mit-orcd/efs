# usage: ticket_series.py LOG... : per ticket stream, the k531-over samples of a client log built with pair_peak.py

import re, sys
for f in sys.argv[1:]:
    print('==', f.split('/')[-2])
    rows = {}
    for l in open(f, errors='replace'):
        m = re.match(r'\S+T(\d\d:\d\d:\d\d)\.\d+Z k531-over shard=(\d+) live=(\d+) by=sample', l)
        if m:
            rows.setdefault(int(m[2]), []).append((m[1], int(m[3])))
    for s, r in rows.items():
        drops = [(t, p, v) for (_, p), (t, v) in zip(r, r[1:]) if v < p]
        full = next((t for t, v in r if v >= 4096), None)
        top = max(v for _, v in r)
        print(f'shard {s}: over half {r[0][0]}..{r[-1][0]}, first>=4096 {full}, max {top}, last value {r[-1][1]}, '
              f'drops {len(drops)} (tickets given back {sum(p - v for _, p, v in drops)}), last drop {drops[-1] if drops else None}')
        sec = {}
        for t, v in r:
            sec[t] = v
        keys = list(sec)
        print('   live at each 5th second:', ' '.join(f'{k[3:]}={sec[k]}' for k in keys[::5][:24]))
