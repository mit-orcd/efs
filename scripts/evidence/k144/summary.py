#!/usr/bin/env python3
"""summary.py OUT [OUT...]: what each output directory of loop.sh holds: runs, rounds, wrong reads, restarts of member 1,
neighbour runs, and per round the files acknowledged (acked, acked_while_down) and the catch-up time."""
import collections, glob, json, statistics, sys

for out in sys.argv[1:]:
    rows = [x.split('\t') for x in open(out + '/runs.tsv').read().splitlines()]
    e = [x for x in rows if x[0] == 'e3']
    n = [x for x in rows if x[0] == 'n']
    rounds, hits = [], 0
    for p in glob.glob(out + '/e3-*.log'):
        text = open(p, errors='replace').read()
        hits += any(x in text for x in ('K144 HIT', 'served wrong reads', 'mismatch len='))
        rounds += [json.loads(x[len('E3 catch-up round '):]) for x in text.splitlines()
                   if x.startswith('E3 catch-up round ')]
    print(out)
    print('  e3 runs %d, rc 0 %d; rounds %d; runs with a wrong read %d' %
          (len(e), sum(x[3] == '0' for x in e), len(rounds), hits))
    for x in e:
        if x[3] != '0' or x[6] != '0':
            print('  not clean: e3 worker %s run %s rc %s hit %s' % (x[1], x[2], x[3], x[6]))
    m1 = collections.Counter(r['signal'] for r in rounds if r['victim'] == 1)
    print('  restarts of member 1: %s' % dict(m1))
    print('  neighbour runs %d, rc 0 %d' % (len(n), sum(x[3] == '0' for x in n)))
    for x in n:
        if x[3] != '0':
            print('  neighbour not rc 0: %s run %s rc %s' % (x[1], x[2], x[3]))
    if rows:
        starts = [int(x[7]) for x in rows]
        print('  span %d min' % ((max(int(x[7]) + int(x[4]) for x in rows) - min(starts)) // 60))
    for f in ('acked', 'acked_while_down', 'catchup_s'):
        v = [r[f] for r in rounds]
        if v:
            print('  %s min/median/max %s/%s/%s' % (f, min(v), statistics.median(v), max(v)))
    if rounds:
        print('  rounds with acked >= 2000: %d; probe reads ok %d, transient %d, bad %d' %
              (sum(r['acked'] >= 2000 for r in rounds), sum(r['probe']['ok'] for r in rounds),
               sum(r['probe']['transient'] for r in rounds), sum(r['probe']['bad'] for r in rounds)))
