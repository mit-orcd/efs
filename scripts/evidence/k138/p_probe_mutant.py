#!/usr/bin/env python3
"""K154 mutant: the gate does not probe the parent's shard when it lies in the other group (the pre-K154 rule).

Run in a disposable copy of the fixed tree, build efsd/faults and run tests/test_k154_foreign_retry.py:
the cross-group unlink must exit 1 (re-created name removed). A build or setup failure is not a kill.
"""
from pathlib import Path
p = Path('src/server/raft_host.c')
s = p.read_text()
a = '    if (hit || old == shard)\n        return hit;\n    hit = host_opid_replay(h, old, q, rep);'
assert s.count(a) == 1
p.write_text(s.replace(a, a.replace('old == shard', 'old == shard || efs_raft_shard_group(old) != efs_raft_shard_group(shard)')))
print('K154 mutant: the parent shard in a foreign group is not probed')
