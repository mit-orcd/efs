#!/usr/bin/env python3
"""python3 count_forwards.py <run_matrix.sh out dir>

K205: from the logs of the running members (the stopped one's are left out) of a matrix built with trace_forward.py, the forwards that waited the transport bound
(forward-slow, ms >= 29000) per run and command, split into the commands the cut covers (DECIDE 6, RESOLVE 7, DROP 8,
TXN_RETIRE 83, batched 88 of 7 or 8) and all others, and the forward-cut lines with the longest forward-slow of a covered
command (any duration of 1 s or more is logged). Per run also the mount's lost put-ticket exchanges that ended a call, with
the stopped member (K205 path b), with a running one, and without any connection (nid=0), and the driver's verdict.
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
runs = runs_covered = runs_other = runs_ticket = runs_ticket_running = runs_ticket_none = 0
longest = 0
for run in sorted(p for p in Path(sys.argv[1]).glob('stall-*') if p.is_dir()):
    waits, cuts = collections.Counter(), collections.Counter()
    nid = run.name.split('-')[3]  # stall-<lead0>-<lead2>-<stopped>-<round>
    stopped = 'n%s.log' % nid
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
    mnt = run / 'mnt.log'
    # lost put-ticket exchanges that ended the call ("-> NET": the retry pause hit the deadline). To the stopped member
    # they are K205 path b; "; another voter" lines were retried and are not counted.
    text = mnt.read_text(errors='replace') if mnt.exists() else ''
    ids = re.findall(r'put-ticket: lost exchange .* nid=(\d+) .*-> NET', text)
    ticket, ticket_none = ids.count(nid), ids.count('0')  # nid=0: no connection to any member could be taken
    ticket_running = len(ids) - ticket - ticket_none
    runs_ticket += bool(ticket)
    runs_ticket_running += bool(ticket_running)
    runs_ticket_none += bool(ticket_none)
    out =(run / 'run.log').read_text(errors='replace') if (run / 'run.log').exists() else ''
    verdict = re.findall(r'"verdict": "[A-Z]+", "bad": \[[^]]*\]', out)
    runs += 1
    runs_covered += any(covered(*k) for k in waits)
    runs_other += any(not covered(*k) for k in waits)
    total.update(waits)
    by = collections.Counter()
    for k, v in waits.items():
        by[name(*k)] += v
    print(run.name, '30s-waits', dict(by) or '{}', 'cuts', dict(cuts) or '{}', 'ticket-lost', ticket, 'running', ticket_running, 'no-conn', ticket_none, *verdict[-1:])
print('runs %d; runs with a 30 s wait: covered commands %d, other commands %d' % (runs, runs_covered, runs_other))
for title, want in (('covered', True), ('other', False)):
    by = collections.Counter()
    for k, v in total.items():
        if covered(*k) == want:
            by[name(*k)] += v
    print('30 s waits, %s:' % title, dict(by) or '{}')
print('longest logged forward of a covered command: %d ms' % longest)
print('runs with a put-ticket call ending in NET: stopped member %d, running member %d, no connection %d' % (runs_ticket, runs_ticket_running, runs_ticket_none))
