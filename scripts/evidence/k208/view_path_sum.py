#!/usr/bin/env python3
"""K208, evidence only: for the mount logs of runs on a view_path_patch.py build, group the stale rounds that asked the
writer view by what the client knew when it asked, and show where a slow round's time went.

    python3 view_path_sum.py DIR_WITH_A_LOGS...   (each argument is a kept work directory; reads */a.log)"""
import collections
import glob
import re
import sys
from datetime import datetime

VIEW = re.compile(r'^(\S+Z) k208-view ino=(\d+) ci=(\d+) newest=(\d+) record=(\d+) captured=(\d)')
ANSWER = re.compile(r'k208-answer ci=\d+ view_ino=(\d+) rc=(-?\d+) authority=(\d+) retry=(-?\d+)')
ROUND = re.compile(r'^(\S+Z) report-stale: .*?pull_ms=(\d+)')


def at(t):
    return datetime.fromisoformat(t.replace('Z', '+00:00')).timestamp()


tot = collections.Counter()
first_wait = []
for d in sys.argv[1:]:
    for log in glob.glob(f'{d}/*/a.log') + glob.glob(f'{d}/a.log'):
        asks, said = [], []
        for line in open(log, errors='replace'):
            if m := VIEW.match(line):
                asks.append((at(m[1]), int(m[4]), int(m[5]), int(m[6])))
            elif m := ANSWER.search(line):
                said.append(m.groups())
            elif m := ROUND.match(line):
                pull = int(m[2])
                speed = 'slow' if pull >= 2000 else 'fast'
                if not asks:
                    tot[speed, 'asked the view for nothing'] += 1
                    said = []
                    continue
                kinds = {('newest=0' if not n else 'record==newest' if r == n else
                          'record>newest' if r > n else 'record<newest', f'captured={c}') for _, n, r, c in asks}
                tot[speed, ' + '.join(' '.join(k) for k in sorted(kinds))] += 1
                if speed == 'slow':
                    gaps = [b[0] - a[0] for a, b in zip(asks, asks[1:])]
                    first_wait.append((len(asks), round(gaps[0], 3) if gaps else None,
                                       round(max(gaps[1:]), 3) if len(gaps) > 1 else None, pull))
                    tot[speed, 'answers: ' + ', '.join(sorted({
                        f'rc={rc} authority{"==" if int(a) == asks[0][2] else "!="}record retry={r}'
                        for _, rc, a, r in said})) if said else speed + ' answers: none logged'] += 1
                asks, said = [], []
for k, v in sorted(tot.items()):
    print(v, *k)
print('slow rounds: (chunks asked, s from first ask to second, longest later gap s, pull_ms)')
for w in first_wait:
    print(' ', w)
