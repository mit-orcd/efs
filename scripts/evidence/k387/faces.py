#!/usr/bin/env python3
"""K387 proof 1: failing copies by face. Usage: faces.py '/data1/0*/RUN/*-*-*' (on the host that ran them).

Per copy from test.out: the exit status and the failed calls' durations. From the mount log: the `why=` values
on `wait-over` lines, down marks, lost put ADMITs (nid=0: no connection to any voter, nothing sent) and the
probe's lines."""
import collections, glob, re, sys
from pathlib import Path

arms = collections.defaultdict(list)
for d in sorted(glob.glob(sys.argv[1])):
    d = Path(d)
    arm, rnd, i = d.name.rsplit('-', 2)
    out = (d / 'test.out').read_text(errors='replace')
    rc = re.findall(r'^rc=(\d+)', out, re.M)
    log = ''.join(p.read_text(errors='replace') for p in d.glob('c-*/mnt1-*.log'))
    secs = [float(x) for x in re.findall(r"\('?[\d.]+'?, '\w+', ([\d.]+), 5\)", out.split('AssertionError:')[-1])]
    nid = re.findall(r'lost exchange op=0 \S+ nid=(\d+)', log)
    row = dict(rnd=int(rnd), i=int(i), rc=rc[-1] if rc else '?', secs=secs,
               why=collections.Counter(w for w in re.findall(r'wait-over .*? why=([\w:-]+)', log) if w != 'none'),
               marks=len(re.findall(r'node-dial-silent:|node-waiter-cut:', log)),
               nid0=nid.count('0'), nidn=len(nid) - nid.count('0'),
               kept=log.count('k387-kept'), noans=len(re.findall(r'k387-mark .*no-answer', log)),
               noconn=len(re.findall(r'k387-mark .*no-conn', log)), lost=log.count('k387-lost'),
               req=len(re.findall(r'k387-req .*ok=1', log)), pool=log.count('checkout deadline reached'))
    arms[arm].append(row)

for arm, rows in arms.items():
    for rounds in (sorted({r['rnd'] for r in rows}), [4, 5, 6], [2, 3]):
        sel = [r for r in rows if r['rnd'] in rounds]
        if not sel:
            continue
        bad = [r for r in sel if r['rc'] != '0']
        face = collections.Counter()
        for r in bad:
            names = {('ticket-refused(nid=0)' if w == 'ticket-refused' and r['nid0'] and not r['nidn'] else w) for w in r['why']}
            if r['marks']:
                names.add('down-mark')
            face['+'.join(sorted(names)) or 'no-cause-line'] += 1
        print(f'{arm} rounds {rounds}: {len(bad)} failed of {len(sel)}; by face {dict(face)}; '
              f'copies with a down mark {sum(1 for r in bad if r["marks"])}, ticket-refused {sum(1 for r in bad if "ticket-refused" in r["why"])}, '
              f'dial-silent {sum(1 for r in bad if "dial-silent" in r["why"])}, busy-answer {sum(1 for r in bad if "busy-answer" in r["why"])}; '
              f'fsync s {min((s for r in bad for s in r["secs"]), default=0)}-{max((s for r in bad for s in r["secs"]), default=0)}')
    for r in rows:
        if r['rc'] != '0':
            print(f'  {arm}-{r["rnd"]}-{r["i"]} rc={r["rc"]} s={r["secs"]} why={dict(r["why"])} marks={r["marks"]} nid0={r["nid0"]} nidn={r["nidn"]} '
                  f'pool={r["pool"]} kept={r["kept"]} noans={r["noans"]} noconn={r["noconn"]} lost={r["lost"]} req={r["req"]}')
    print(f'  {arm}: probe answered lines {sum(r["kept"] for r in rows)}, unanswered {sum(r["noans"] for r in rows)}, '
          f'no probe conn {sum(r["noconn"] for r in rows)}, probe conn lost {sum(r["lost"] for r in rows)}, request conns opened {sum(r["req"] for r in rows)}')
