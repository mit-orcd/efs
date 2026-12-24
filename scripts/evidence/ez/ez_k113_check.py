#!/usr/bin/env python3
"""K113 log checks for one distinct-host run of ez_k113.py.

  python3 ez_k113_check.py LOGDIR REJOIN            (REJOIN = member number, 3 in the cell)

Per Raft group, on the rejoining member's log (n{REJOIN}.log, EFS_RAFT_DBG=1):
  offer    `on_snap_req from=F incl=N off=0 done=D` (logged before the host decides; N is an image
           the leader offers at offset 0)
  start    the first offer of an import: the first off=0 offer after the previous install
  install  `on_snap_req INSTALLED incl=N`
Refusals are NOT logged: raft.c on_snap_req returns silently when the host answers EFS_ERR_AGAIN
(snap_import_active, raft_host.c:5032). So "refused" below is the set of distinct newer images offered
(off=0) between an import's start and its install; it is a count of offers, not of refusals.
A late ACK for an older image (raft.c on_snap_rep) is not logged at all: reported missing, not inferred.
"""
import re, sys
from pathlib import Path

logdir, rejoin = Path(sys.argv[1]), int(sys.argv[2])
lines = (logdir / f'n{rejoin}.log').read_text(errors='replace').splitlines()
events = {}  # group -> list of ('offer', incl) | ('install', incl)
for l in lines:
    m = re.search(r'raft\[(\d+)\]: on_snap_req from=\d+ incl=(\d+) off=0 done=\d', l)
    if m:
        events.setdefault(int(m.group(1)), []).append(('offer', int(m.group(2))))
    m = re.search(r'raft\[(\d+)\]: on_snap_req INSTALLED incl=(\d+)', l)
    if m:
        events.setdefault(int(m.group(1)), []).append(('install', int(m.group(2))))
for g in sorted(events):
    ev, imports, cur = events[g], [], None
    for kind, incl in ev:
        if kind == 'offer':
            if cur is None:
                cur = {'start': incl, 'offered': set(), 'install': None}
                imports.append(cur)
            cur['offered'].add(incl)
        elif cur is not None:
            cur['install'] = incl
            cur = None
    for k, imp in enumerate(imports, 1):
        newer = sorted(i for i in imp['offered'] if i > imp['start'])
        same = imp['install'] == imp['start']
        print(f"group {g} import {k}: start incl={imp['start']} install incl={imp['install']} "
              f"same image={'yes' if same else 'NO'} newer images offered={len(newer)} {newer[:6]}")
print('late ACK for an older image: NOT LOGGED (raft.c on_snap_rep returns silently); reported missing')
