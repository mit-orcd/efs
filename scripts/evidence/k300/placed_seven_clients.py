#!/usr/bin/env python3
"""K300: scripts/evidence/k21/seven_clients.py with the two metadata leaders moved where K300_PLACE says.

K300_PLACE="A,B": after the cluster forms and before any mount, group 0 is led by member A and group 2 by member B
(efs-mgmt raft-step-down, tests/k33_daemons.place_leaders). Run from a built tree with the same arguments.
"""
import os, runpy, sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'scripts/evidence/v1'))
import common as h  # noqa: E402

formed = h.form


def form(c, *args, **kw):
    formed(c, *args, **kw)
    for group, member in zip((0, 2), map(int, os.environ['K300_PLACE'].split(','))):
        h.place_leaders(c, member, groups=(group,))


h.form = form
sys.argv[0] = str(Path.cwd() / 'scripts/evidence/k21/seven_clients.py')
runpy.run_path(sys.argv[0], run_name='__main__')
