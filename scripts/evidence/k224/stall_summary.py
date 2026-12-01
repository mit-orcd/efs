#!/usr/bin/env python3
"""python3 stall_summary.py <out directory of stall_series.sh>: the numbers per build (times in microseconds)."""
import json, sys
from pathlib import Path
from statistics import median

out = Path(sys.argv[1])


def runs(prefix):
    return {int(p.parent.name.rsplit('-', 1)[1]): json.loads(p.read_text()) for p in out.glob(prefix + '-*/result.json')}


def mm(v):
    return '%d / %d' % (median(v), max(v))


for n in (1000, 1300):
    for build in ('devel', 'head'):
        r = list(runs('stall-%s-%d' % (build, n)).values())
        holds = [h for x in r for h in x['whole_set']['hold_us']]
        print('files=%d %-5s runs=%d whole-set snapshots=%d inos<=%d chunk records<=%d failed=%d hold median/max %s' %
              (n, build, len(r), len(holds), max(x['whole_set']['inos_max'] for x in r),
               max(x['whole_set']['chunks_max'] for x in r), sum(x['whole_set']['report_failed'] for x in r), mm(holds)))
        for bs in ('131072', '4096'):
            s = [x['storm'][bs] for x in r]
            print('  read %6s: reads %d; longest per run, median/max: overlapping a snapshot %s; whole phase %s; '
                  'no writer %s' % (bs, sum(x['reads'] for x in s), mm([x['overlapping_max_us'] for x in s]),
                                    mm([x['max_us'] for x in s]), mm([x['quiet'][bs]['max_us'] for x in r])))
d, h = runs('contend-devel'), runs('contend-head')
for call in ('stat', 'truncate'):
    both = sorted(set(d) & set(h))
    ratio = [h[i][call]['per_s'] / d[i][call]['per_s'] for i in both]
    print('%-8s 16 processes, %d rounds: devel %d/s head %d/s (medians); head/devel per round median %.3f (%.3f to %.3f), '
          'below 1 in %d; longest call median/max devel %s head %s' %
          (call, len(both), median(d[i][call]['per_s'] for i in both), median(h[i][call]['per_s'] for i in both),
           median(ratio), min(ratio), max(ratio), sum(x < 1 for x in ratio),
           mm([d[i][call]['max_us'] for i in both]), mm([h[i][call]['max_us'] for i in both])))
