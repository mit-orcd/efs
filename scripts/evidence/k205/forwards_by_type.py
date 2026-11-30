#!/usr/bin/env python3
"""forwards_by_type.py <log directory or .tar.gz> ...: member-to-member forwards in the logs of runs traced by
trace_forward.py, per input and per type: inode requests (rpc=<message type>) and raft commands (cmd=<tag>[/<sub>]).
The log of the member a run stopped is left out (its own forwards span the stop): the run directory names it, as
stall-<l0>-<l2>-<stop>-<n> or <build>-<l0>-<l2>-<stop>-<hold|before>-<n>. A command's second byte is a sub-command
only for cmd 88 and is dropped otherwise. "slow" lines are forwards that took 1 s or more or failed; the columns are
how many took 10 s or more and 29 s or more, the longest, and how many forward-cut lines the type has. A forward still
waiting when a member's log ends prints nothing. Copies of a member log inside run.log are not counted."""
import collections, re, sys, tarfile
from pathlib import Path

SLOW = re.compile(r'raft-host: forward-slow (rpc=\d+|cmd=\d+(?: sub=\d+)?).*? ms=(\d+)')
CUT = re.compile(r'raft-host: forward-cut (rpc=\d+|cmd=\d+(?: sub=\d+)?)')
MEMBER = re.compile(r'(^|/)n(\d+)\.log$')
STOPPED = re.compile(r'(?:stall-\d+-\d+-(\d+)-\d+|[A-Za-z]+-\d+-\d+-(\d+)-(?:hold|before)-\d+)/')


def member(name):
    """True for the log of a member the run did not stop."""
    m = MEMBER.search(name)
    if not m:
        return False
    stop = STOPPED.search(name)
    return not stop or m.group(2) != (stop.group(1) or stop.group(2))


def logs(path):
    if path.is_dir():
        for f in sorted(path.rglob('*.log')):
            if member(str(f)):
                yield f.read_text(errors='replace')
        return
    with tarfile.open(path) as t:
        for m in t:
            if m.isfile() and member(m.name):
                yield t.extractfile(m).read().decode(errors='replace')


def key(s):
    kind, _, second = s.partition(' sub=')
    return f'{kind}/{second}' if kind == 'cmd=88' else kind


for arg in sys.argv[1:]:
    rows = collections.defaultdict(lambda: [0, 0, 0, 0, 0])
    n = 0
    for text in logs(Path(arg)):
        n += 1
        for m in SLOW.finditer(text):
            r, ms = rows[key(m.group(1))], int(m.group(2))
            r[0] += 1
            r[1] += ms >= 10000
            r[2] += ms >= 29000
            r[3] = max(r[3], ms)
        for m in CUT.finditer(text):
            rows[key(m.group(1))][4] += 1
    print(f'== {Path(arg).name}: {n} member logs')
    print('type          slow  >=10s  >=29s  longest_ms  cuts')
    for k in sorted(rows, key=lambda k: (k.split('=')[0], [int(x) for x in re.findall(r'\d+', k)])):
        a = rows[k]
        print(f'{k:<12} {a[0]:>5} {a[1]:>6} {a[2]:>6} {a[3]:>11} {a[4]:>5}')
