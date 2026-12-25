#!/usr/bin/env python3
"""usage: make_cells.py TREE BYTES: copies of the K106 cell with the Raft log cut every BYTES of commands.
Writes TREE/tests/cell_cut.py and cell_cut_killed.py (member 3 SIGKILLed instead of stopped). The test drops every
EFS_FAULT_ variable of its environment, so the copy sets EFS_FAULT_SNAP_BYTES itself. Needs an EFS_FAULTS=1 build."""
import sys
from pathlib import Path


def once(src, old, new):
    assert src.count(old) == 1, old
    return src.replace(old, new)


t, n = Path(sys.argv[1]) / 'tests', int(sys.argv[2])
line = "    env['EFS_TRANSPORT'] = os.environ.get('K106_TRANSPORT', 'tcp')"
cut = once((t / 'test_k106_halt_fsync_live.py').read_text(), line, f"    env['EFS_FAULT_SNAP_BYTES'] = '{n}'\n{line}")
(t / 'cell_cut.py').write_text(cut)
cut = once(cut, 'c.procs[STOP].send_signal(signal.SIGSTOP)', "c.stop(STOP, signal.SIGKILL); print('  member killed', flush=True)")
(t / 'cell_cut_killed.py').write_text(once(cut, 'c.procs[STOP].send_signal(signal.SIGCONT)\n        th.join', 'pass\n        th.join'))
