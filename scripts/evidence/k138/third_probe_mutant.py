#!/usr/bin/env python3
"""K138 mutant 2: keep only the third candidate probe (the parent's inode shard).

Run in a disposable copy of the fixed tree, build tests/test_namespace_session and run it:
split_retry_windows must abort in the reverse order (the retry applied first; the original's
receipt lives on the admitted/current shard). A build or setup failure is not a kill.
"""
from pathlib import Path
p = Path('src/meta/meta_apply/namespace.c')
s = p.read_text()
a = '    for (int i = 0; i < 3; i++) {\n        if (i && (cand[i] == cand[0]'
assert s.count(a) == 1
p.write_text(s.replace(a, a.replace('int i = 0', 'int i = 2')))
print('K138 mutant 2: only the parent inode shard is probed')
