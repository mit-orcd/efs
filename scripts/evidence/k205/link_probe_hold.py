#!/usr/bin/env python3
"""link_probe_hold.py <tree>: evidence only, never commit the result. Adds one EFS_FAULTS hold to the LINK handler of
<tree>/src/server/raft_host.c, between the op-id receipt probe and the name lookup (EFS_FAULT_LINK_HOLD_PROBED_FILE),
for link_replay.py. Apply to a copy of the tree, then: make all tests/faults/efsd."""
import sys
from pathlib import Path

p = Path(sys.argv[1]) / 'src/server/raft_host.c'
s = p.read_text()
start = s.index('void server_raft_host_link(')
a = '''    if (rc == EFS_OK) {
        rc = efs_meta_apply_lookup_tx(h->kv, new_parent, new_name, host_txn_coord, h, &dent);'''
at = s.index(a, start)
assert at - start < 6000, 'anchor is not in the LINK handler'
s = s[:at] + '''#if EFS_FAULTS
    if (rc == EFS_OK)
        host_fault_hold_file("EFS_FAULT_LINK_HOLD_PROBED_FILE");
#endif
''' + s[at:]
p.write_text(s)
print('patched')
