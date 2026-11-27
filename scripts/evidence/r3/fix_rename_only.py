#!/usr/bin/env python3
"""Experiment only: drop the inode-only dirty mark that a committed rename makes in src/client/ops.c (nothing else).
usage: fix_rename_only.py TREE"""
import sys
from pathlib import Path
p = Path(sys.argv[1]) / 'src/client/ops.c'
s = p.read_text()
old = '    if (!efs_mode_is_dir(out.mode))\n        efs_client_mark_ino_dirty(ino);\n'
assert s.count(old) == 1
p.write_text(s.replace(old, ''))
print('rename mark removed', p)
