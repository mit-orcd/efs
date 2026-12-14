#!/usr/bin/env python3
"""K387 peer arm: per copy, what the members lost or failed to open while starved, beside what the mount saw.
Usage: peer_count.py '/data1/0*/RUN/*-*-*'. "During" is from a member's first `accept-starved: set` to its
`cleared`. Read by the rule on the proofs page."""
import collections, glob, re, sys
from pathlib import Path

LOSS = ('drop', 'reap', 'closed', 'hbdrop', 'raftdrop', 'newfail', 'pooldialfail')
tot = collections.defaultdict(collections.Counter)
for d in sorted(glob.glob(sys.argv[1])):
    d = Path(d)
    arm, rnd, i = d.name.rsplit('-', 2)
    out = (d / 'test.out').read_text(errors='replace')
    rc = (re.findall(r'^rc=(\d+)', out, re.M) or ['?'])[-1]
    mnt = ''.join(p.read_text(errors='replace') for p in d.glob('c-*/mnt1-*.log'))
    lost, opened, putbusy = collections.Counter(), collections.Counter(), 0
    for p in d.glob('c-*/n[0-9].log'):
        on = False
        for line in p.read_text(errors='replace').splitlines():
            if 'accept-starved: set' in line:
                on = True
            elif 'accept-starved: cleared' in line:
                on = False
            if not on:
                continue
            m = re.search(r'k387-peer (\w+) (\S+)', line)
            if m and m[1] in LOSS:
                lost[f'{m[1]}:{m[2]}' if m[1] in ('drop', 'newfail') else m[1]] += 1
            elif m:
                opened[m[1]] += 1
            putbusy += bool(re.search(r'put-slow .*rc=-13', line))
    why = collections.Counter(w for w in re.findall(r'wait-over .*? why=([\w:-]+)', mnt) if w != 'none')
    busy = collections.Counter(re.findall(r'k387-busy what=put node=(\d+)', mnt))
    marks = len(re.findall(r'node-dial-silent:|node-waiter-cut:|k387-mark ', mnt))
    bad = rc != '0'
    t = tot[arm]
    t['copies'] += 1
    t['failed'] += bad
    t['failed with busy-answer'] += bad and 'busy-answer' in why
    t['failed with no voter conn'] += bad and any(w.startswith(('no-voter-conn', 'ticket-refused')) for w in why)
    t['failed with a down mark'] += bad and marks > 0
    t['failed, other or no cause'] += bad and not marks and not any(w.startswith(('busy', 'no-voter', 'ticket')) for w in why)
    t['copies with any BUSY put reply'] += bool(busy)
    t['BUSY put replies'] += sum(busy.values())
    t['member put-slow rc=-13 while starved'] += putbusy
    if bad:
        secs = [float(x) for x in re.findall(r"\('?[\d.]+'?, '\w+', ([\d.]+), 5\)", out.split('AssertionError:')[-1])]
        print(f'{d.name} rc={rc} s={secs} why={dict(why)} marks={marks} busy_from={dict(busy)} '
              f'put_slow13={putbusy} lost_or_failed={dict(lost)} opened_while_starved={dict(opened)}')
    for k, v in lost.items():
        t[f'while starved: {k}'] += v
for arm, t in tot.items():
    print(f'== {arm}')
    for k, v in t.items():
        print(f'  {k}: {v}')
