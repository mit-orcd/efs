#!/usr/bin/env python3
"""sweep_floors.py TREE: on a copy of the tree, never on the branch: walk the seen-epoch table from 64 entries (not
4096) and accept EFS_CLIENT_META_MB from 1 (not 16), so epoch_bound.py reaches row eviction and the drop of entries
with a few thousand files. The walk and the eviction code are unchanged."""
import pathlib, sys

for name, old, new in (('src/client/ops.c', '#define EPOCH_SWEEP_MIN 4096u', '#define EPOCH_SWEEP_MIN 64u'),
                       ('src/common/stage_limit.h', 'v >= 16 && v <= (1UL << 20)', 'v >= 1 && v <= (1UL << 20)')):
    path = pathlib.Path(sys.argv[1]) / name
    text = path.read_text()
    assert text.count(old) == 1, (name, old)
    path.write_text(text.replace(old, new))
