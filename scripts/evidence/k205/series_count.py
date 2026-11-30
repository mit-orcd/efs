#!/usr/bin/env python3
"""python3 series_count.py <directory of member logs> [<member the run stopped>]

K205: what a run of the traced tree (trace_forward.py, EFS_K205_ALL_PREPARE=1) did with forwarded PREPAREs, from
n<member>.log: exchanges, cut ones by reason, refusals at dispatch of a sender that had closed, and every forward of
29 s or more. For each refusal it says how long before it another member had cut a PREPARE to this member because of a
newer leader (the member's own role lines are rate limited and say nothing about its role at that moment). The stopped
member's own forward lines span the stop and are left out of the forward counts."""
import collections, re, sys
from datetime import datetime
from pathlib import Path

logs = {int(f.stem[1:]): f.read_text(errors='replace').splitlines() for f in sorted(Path(sys.argv[1]).glob('n[0-9].log'))}
assert logs, 'no n<member>.log'
stopped = int(sys.argv[2]) if len(sys.argv) > 2 else None
REFUSED = re.compile(r'^(\S+) handler: forwarded PREPARE refused, sender closed group=(\d+)')
CUT = re.compile(r'^(\S+) raft-host: forward-cut cmd=(\d+) sub=(\d+) group=(\d+) to=(\d+) .*why=(\w+)')
cuts = [m for lines in logs.values() for m in map(CUT.match, lines)
        if m and (m.group(2) == '5' or m.group(2, 3) == ('88', '5'))]
at = lambda stamp: datetime.strptime(stamp, '%Y-%m-%dT%H:%M:%S.%fZ')
count, slow, refusals = collections.Counter(), [], []
for i, lines in logs.items():
    for line in lines:
        m = REFUSED.match(line)
        if m:
            when, g = m.group(1), int(m.group(2))
            # to= is the raft id, member - 1
            before = [c.group(1) for c in cuts if (int(c.group(4)), int(c.group(5)), c.group(6)) == (g, i - 1, 'leader')
                      and c.group(1) <= when]
            refusals.append({'member': i, 'group': g, 'at': when,
                             's_after_a_leader_cut': round((at(when) - at(max(before))).total_seconds(), 3) if before else None})
        if i == stopped:
            continue
        if 'raft-host: forward-prepare ' in line:
            count['PREPARE exchanges'] += 1
            count['PREPARE exchanges not answered OK'] += ' rc=0 reply=0 ' not in line
        cut = CUT.match(line)
        if cut:
            prepare = cut.group(2) == '5' or cut.group(2, 3) == ('88', '5')
            count[f'forward-cut {"PREPARE" if prepare else "other"} why={cut.group(6)}'] += 1
        s = re.search(r'forward-slow .*?ms=(\d+)', line)
        if s and int(s.group(1)) >= 29000:
            slow.append(line[:260])
print(Path(sys.argv[1]).name, 'stopped member', stopped, dict(count))
print('  refused at dispatch:', len(refusals))
for r in refusals:
    print('   ', r)
print('  forwards of 29 s or more:', len(slow))
for x in sorted(slow)[:20]:
    print('   ', x)
