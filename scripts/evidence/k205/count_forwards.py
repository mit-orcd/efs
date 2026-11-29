#!/usr/bin/env python3
"""python3 count_forwards.py <run_matrix.sh out dir>

K205: from the logs of the running members (the stopped one's are left out) of a matrix built with trace_forward.py, the forwards that waited the transport bound
(forward-slow, ms >= 29000) per run and command, split into the commands the cut covers (DECIDE 6, RESOLVE 7, DROP 8,
TXN_RETIRE 83, batched 88 of 7 or 8) and all others, and the forward-cut lines with the longest forward-slow of a covered
command (any duration of 1 s or more is logged).
"""
import collections, re, sys
from pathlib import Path

SLOW = re.compile(r'forward-slow cmd=(\d+)(?: sub=(\d+))? group=\d+ to=\d+ ms=(\d+)')
CUT = re.compile(r'forward-cut cmd=(\d+) sub=(\d+)')
NAMES = {0: 'read-proof', 40: 'PUT_TICKET_STATUS', 5: 'PREPARE', 6: 'DECIDE', 7: 'RESOLVE', 8: 'DROP', 15: 'TRUNCATE', 41: 'REPORT_PUBLISH', 83: 'TXN_RETIRE',
         88: 'TXN_BATCH'}


def name(cmd, sub):
    base = NAMES.get(cmd, str(cmd))
    return base + '(' + (NAMES.get(sub, str(sub)) if sub else 'sub not traced') + ')' if cmd == 88 else base


def covered(cmd, sub):
    return cmd in (6, 7, 8, 83) or (cmd == 88 and sub in (7, 8))


total = collections.Counter()
runs = runs_covered = runs_other = 0
longest = 0
for run in sorted(p for p in Path(sys.argv[1]).glob('stall-*') if p.is_dir()):
    waits, cuts = collections.Counter(), collections.Counter()
    stopped = 'n%s.log' % run.name.split('-')[3]  # stall-<lead0>-<lead2>-<stopped>-<round>
    for log in sorted(run.glob('n*.log')):
        if log.name == stopped:
            continue  # a forward of the stopped member itself measures its freeze
        text = log.read_text(errors='replace')
        for m in SLOW.finditer(text):
            cmd, sub, ms = (int(x or 0) for x in m.groups())  # an older trace has no sub=
            if covered(cmd, sub):
                longest = max(longest, ms)
            if ms >= 29000:
                waits[(cmd, sub)] += 1
        for m in CUT.finditer(text):
            cuts[name(*map(int, m.groups()))] += 1
    runs += 1
    runs_covered += any(covered(*k) for k in waits)
    runs_other += any(not covered(*k) for k in waits)
    total.update(waits)
    by = collections.Counter()
    for k, v in waits.items():
        by[name(*k)] += v
    print(run.name, '30s-waits', dict(by) or '{}', 'cuts', dict(cuts) or '{}')
print('runs %d; runs with a 30 s wait: covered commands %d, other commands %d' % (runs, runs_covered, runs_other))
for title, want in (('covered', True), ('other', False)):
    by = collections.Counter()
    for k, v in total.items():
        if covered(*k) == want:
            by[name(*k)] += v
    print('30 s waits, %s:' % title, dict(by) or '{}')
print('longest logged forward of a covered command: %d ms' % longest)
