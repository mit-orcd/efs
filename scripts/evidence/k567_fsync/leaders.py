#!/usr/bin/env python3
"""K567: who leads which group in a three-member cluster nobody places. EFS_STORE_ROOT=... python3 leaders.py TREE"""
import os, signal, sys, tempfile, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402

work = Path(tempfile.mkdtemp(prefix='k567lead-', dir=os.environ['TMPDIR']))
c = k.Cluster(work, 'c', [1, 2, 3], dict(os.environ, EFS_TRANSPORT='tcp'))
counts = {}


def look(label):
    c.wait_voters([1, 2, 3], lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    time.sleep(3)
    got = c.leader_placement(1)
    by = {c.node_id(i): i for i in (1, 2, 3)}
    who = {g: by[n] for g, n in got.items()}
    print(label, 'group -> leading member', who, flush=True)
    counts[len(set(who.values()))] = counts.get(len(set(who.values())), 0) + 1


try:
    for i in (1, 2, 3):
        c.start(i, join=1 if i > 1 else None, quota='256M')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members', timeout=120)
    look('after formation')
    print(k.mgmt(c.env, 'raft-status', c.ep(1))[1])
    counts.clear()
    for n in range(10):
        for i in (1, 2, 3):
            c.stop(i, signal.SIGKILL)
        for i in (1, 2, 3):
            c.restart(i, quota='256M')
        look(f'restart {n + 1}')
    print('after restarts of all three: {number of different leaders: times}', counts)
finally:
    c.stop_all()
