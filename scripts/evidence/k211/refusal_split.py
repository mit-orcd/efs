#!/usr/bin/env python3
"""K211: what the refused publications of append_beside.py runs met, and which member saw what.

refusal_split.py DIR...  each DIR as report_refusals.py reads it (member*.log with unit_refusal_hooks.py lines; rows
from bar_window.py patch are used when present). Prints, over all DIRs: the "aborted" REPORT answers by what their
refused PREPAREs met ("open": the reservations' cursor; "bar": a lane's append bar with the cursor not refusing;
"intent": another transaction's row, by the holder's rows); the members that answered the writer's multi-record
REPORTs and the members that logged a "k211 turn" line (piece 3 tree: the member admitting reservations); how the
aborted answers run (per mount and file, in time order, until the next applied one); and, with row lines, how long a
file stays not CLEAR (a reservation open or a bar standing) from one CLEAR to the next.
"""
import collections
import glob
import os
import re
import sys

R = re.compile(r' report-receipt id=(\w+)/\S+?:(\d+) ino=(\d+) nrec=(\d+) .*? rc=(-?\d+) ')
S = re.compile(r' k211 unit-start ino=(\d+) seq=(\d+) t=(\w+)')
P = re.compile(r' k211 prep t=(\w+) kind=(-?\d+) key=(\d+) ino=(\d+) rc=(-?\d+) why=(\S+) holder=(\w+)')
ROW = re.compile(r'k211 row us=(\d+) kind=(\d+) ino=(\d+) lane=(-?\d+) v=(\d+)')
CUR_KIND = 17
total, who, busy, runs = collections.Counter(), collections.Counter(), [], []
for d in sys.argv[1:]:
    receipts, starts, ref, rows = [], {}, collections.defaultdict(list), collections.defaultdict(set)
    answers = collections.defaultdict(list)  # (mount, ino) -> (time, aborted)
    for f in sorted(glob.glob(d + '/member*.log')):
        member, files = os.path.basename(f)[:-4], {}
        for line in open(f, errors='replace'):
            if m := P.search(line):
                if int(m[5]):
                    ref[m[1]].append((m[6].rsplit('/', 1)[-1], m[7]))
                else:
                    rows[m[1]].add(int(m[3]))
            elif m := S.search(line):
                starts[int(m[1]), int(m[2])] = m[3]
            elif m := R.search(line):
                receipts.append((int(m[3]), int(m[2]), int(m[5])))
                if int(m[5]) in (0, -35):
                    answers[m[1], m[3]].append((line.split(' ', 1)[0], int(m[5]) != 0))
                if int(m[4]) > 1:
                    who[f'writer REPORT answered by {member}'] += 1
            elif ' k211 turn ino=' in line:
                who[f'reservation met a turn on {member}'] += 1
            elif member == 'member1' and (m := ROW.search(line)):
                us, kind, ino, lane, v = map(int, m.groups())
                f_ = files.setdefault(ino, [0, {}, None])
                if kind == CUR_KIND:
                    f_[0] = v
                else:
                    f_[1][lane] = v
                clear = not f_[0] and not any(f_[1].values())
                if not clear and f_[2] is None:
                    f_[2] = us
                elif clear and f_[2] is not None:
                    busy.append((us - f_[2]) / 1000)
                    f_[2] = None
    for seen in answers.values():
        k = 0
        for _, aborted in sorted(seen) + [('', False)]:
            if aborted:
                k += 1
            elif k:
                runs.append(k)
                k = 0
    for ino, seq, rc in receipts:
        if rc != -35:
            continue
        found = ref.get(starts.get((ino, seq)), [])
        why = {w for w, _ in found}
        cursor = bool(why & {'publish.c:314', 'pub_stage.c:524'})
        bound = 'open' if cursor else 'bar' if 'publish.c:385' in why else None
        holders = set()
        for w, h in found:
            if w == 'txn.c:268':
                had = rows.get(h, set())
                # kv_key.h kinds: 31 append receipt, 18 reservation row, 14 session row, 5 lane
                holders.add('reservation' if {18, 31} <= had else 'retirement' if {5, 14} <= had else 'step')
        total[bound or '-', '+'.join(sorted(holders)) or '-'] += 1
n = sum(total.values())
print(f'aborted answers {n} (bound, intent holder):')
for (bound, holders), c in total.most_common():
    print(f'{c:6}  {bound:5} {holders}')
for key, pred in (('bound only', lambda b, h: b != '-' and h == '-'), ('bound and intent', lambda b, h: b != '-' and h != '-'),
                  ('intent only', lambda b, h: b == '-' and h != '-'), ('neither', lambda b, h: b == '-' and h == '-')):
    c = sum(v for k, v in total.items() if pred(*k))
    if c:
        print(f'{key}: {c} ({100 * c / n:.0f}%)')
for key, c in sorted(who.items()):
    print(f'{key}: {c}')
if runs:
    runs.sort()
    print('aborted in a row: %d answers in %d runs, median %d p90 %d max %d'
          % (sum(runs), len(runs), runs[len(runs) // 2], runs[int(.9 * len(runs))], runs[-1]))
if busy:
    busy.sort()
    print('not CLEAR, ms (member1): n=%d median %.1f p90 %.1f p99 %.1f max %.1f'
          % (len(busy), busy[len(busy) // 2], busy[int(.9 * len(busy))], busy[int(.99 * len(busy))], busy[-1]))
