#!/usr/bin/env python3
"""K138 mutant: drop the fallback probe (probe only the admitted shard).

Run in a disposable copy of the fixed tree, build tests/test_namespace_session and run it:
split_retry_windows must abort (the retry misses the first attempt's receipt). A build or setup
failure is not a kill.
"""
from pathlib import Path
p = Path('src/meta/meta_apply/namespace.c')
s = p.read_text()
a = '    for (int i = 0; i < 3; i++) {\n        if (i && (cand[i] == cand[0]'
assert s.count(a) == 1
p.write_text(s.replace(a, a.replace('i < 3', 'i < 1')))
print('K138 mutant: fallback probes dropped; only the admitted shard is probed')
