#!/usr/bin/env python3
"""The two run-only member cells cells.sh starts, made from the tree's K106 test: tests/cell_frozen.py (K106_TRUNC from
claude/fix-k510 ae5a02d6d1, its calls moved before the metadata calls, which rename and unlink the file) and
tests/cell_killed.py (the member is killed, not stopped). Run from the tree root; never committed outputs."""
import subprocess
from pathlib import Path

src = Path('tests/test_k106_halt_fsync_live.py').read_text()
a, b = 'c.procs[STOP].send_signal(signal.SIGSTOP)', 'c.procs[STOP].send_signal(signal.SIGCONT)\n        th.join'
assert src.count(a) == 1 and src.count(b) == 1
Path('tests/cell_killed.py').write_text(
    src.replace(a, "c.stop(STOP, signal.SIGKILL); print('  member killed', flush=True)").replace(b, 'pass\n        th.join'))
patch = subprocess.check_output(['git', 'show', 'ae5a02d6d1', '--', 'tests/test_k106_halt_fsync_live.py'])
Path('tests/cell_frozen.py').write_text(src)
subprocess.run(['patch', '-s', 'tests/cell_frozen.py'], input=patch, check=True)
s = Path('tests/cell_frozen.py').read_text()
old = '''                if META:
                    meta_ops(n)
                if TRUNC:
                    trunc_ops(n)
'''
assert s.count(old) == 1
Path('tests/cell_frozen.py').write_text(s.replace(old, '''                if TRUNC:  # before meta_ops, which renames and unlinks f{n}
                    trunc_ops(n)
                if META:
                    meta_ops(n)
'''))
