#!/usr/bin/env python3
"""prepare_kinds.py <run set directory> ...: the PREPAREs forwarded between members in runs traced by trace_forward.py
(daemons started with EFS_K205_ALL_PREPARE=1). Per run set and per set of "<prepare kind>/<key kind>" a batch holds:
forwards, the longest, and every forward of 1 s or more with the run, the forwarding member, whether that member is the
one the run stops (its own forwards span the stop: "own"), and the milliseconds. Also counts forward-cut lines by type.
A run directory holds n<member>.log; the stopped member comes from its name (stall-<l0>-<l2>-<stop>-<n>) or, for a
truncate stop series (trunc-<group>-stop), from the old_leader of the run nearest in time in run.log. A forward still
waiting when a log ends prints nothing."""
import collections, datetime, json, re, sys
from pathlib import Path

LINE = re.compile(r'^(\S+) raft-host: forward-prepare group=\d+ to=\d+ ms=(\d+) rc=(-?\d+) reply=(-?\d+) kinds=(\S+)')
clock = lambda s: datetime.datetime.strptime(s[-12:], '%H:%M:%S.%f')

for top in map(Path, sys.argv[1:]):
    count, longest, slow, cuts, nruns = collections.Counter(), collections.Counter(), [], collections.Counter(), 0
    # tmp/ holds the stores of a run still going
    for d in sorted({f.parent for f in top.rglob('n[0-9].log') if 'tmp' not in f.relative_to(top).parts}):
        nruns += 1
        named = re.match(r'stall-\d+-\d+-(\d+)-\d+$', d.name)
        series = [json.loads(x.split('K204 run ', 1)[1]) for x in (d / 'run.log').read_text(errors='replace').splitlines()
                  if x.startswith('K204 run ')] if not named else []
        for f in sorted(d.glob('n[0-9].log')):
            me = int(f.stem[1:])
            for line in f.read_text(errors='replace').splitlines():
                c = re.search(r'forward-cut (rpc=\d+|cmd=\d+(?: sub=\d+)?)', line)
                if c:
                    cuts[c.group(1)] += 1
                m = LINE.search(line)
                if not m:
                    continue
                sig, ms = ' '.join(sorted(set(m.group(5).split(',')))), int(m.group(2))
                count[sig] += 1
                longest[sig] = max(longest[sig], ms)
                if ms < 1000:
                    continue
                if named:
                    own = me == int(named.group(1))
                else:
                    start = clock(m.group(1).rstrip('Z')) - datetime.timedelta(milliseconds=ms)
                    run = min(series, key=lambda r: abs((clock(r['change_at']) - start).total_seconds()))
                    own = me == run['old_leader']
                slow.append((str(d.relative_to(top)), me, 'own' if own else 'running', ms, m.group(3), m.group(4), sig))
    print(f'== {top.name}: {nruns} runs')
    for sig, n in count.most_common():
        print(f'  {n:>7} forwards  longest_ms {longest[sig]:>6}  kinds {sig}')
    for s in slow:
        print('  slow: run %s member %d (%s) ms=%d rc=%s reply=%s kinds %s' % s)
    print('  forward-cut lines by type:', dict(cuts))
