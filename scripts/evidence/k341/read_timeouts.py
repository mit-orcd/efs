#!/usr/bin/env python3
"""K341: tests/test_k236_cross_mount.py --stat-beside-creates (unchanged bound), then the members' read-timeout lines.
Prints, per member log of the run: admitted-read-timeout lines of a leader (role=2) with no round pending (pending=0),
and all admitted-read-timeout lines. Needs EFS_READ_PROF=1 in the environment (the lines are profile lines).
Usage (tree built with `make all tests/faults/efsd`, EFS_STORE_ROOT set): read_timeouts.py [together|split]"""
import os, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import test_k236_cross_mount as t

real_case = t.stat_beside_creates
PLACE = ' '.join(sys.argv[1:]) or 'split'
assert PLACE in ('together', 'split'), PLACE


def count(cluster):
    allt = leader_idle = 0
    for log in sorted(Path(cluster.dir).glob('n*.log')):
        text = log.read_text(errors='replace')
        lines = [l for l in text.splitlines() if 'admitted-read-timeout' in l]
        idle = [l for l in lines if ' role=2 ' in l and ' pending=0 ' in l]
        allt += len(lines)
        leader_idle += len(idle)
        print('READ_TIMEOUT %s all=%d leader_pending0=%d' % (log.name, len(lines), len(idle)), flush=True)
        for l in idle[:3]:
            print('  ' + l[l.find('raft-host:'):], flush=True)
        for l in [l for l in lines if l not in idle][:3]:
            print('  OTHER ' + l[l.find('raft-host:'):], flush=True)
    print('READ_TIMEOUT_TOTAL all=%d leader_pending0=%d' % (allt, leader_idle), flush=True)


def case(cluster):
    t.k.place_leaders(cluster, 1, groups=(0,))
    t.k.place_leaders(cluster, 2 if PLACE == 'split' else 1, groups=(2,))
    try:
        real_case(cluster)
    finally:
        count(cluster)


t.stat_beside_creates = case
sys.argv = [sys.argv[0], '--stat-beside-creates']
raise SystemExit(t.main())
