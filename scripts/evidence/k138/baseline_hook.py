#!/usr/bin/env python3
"""Add only the FIFO hold to pinned devel (5a0ecccca) for the K138 failing baseline.

Run in a disposable `git archive` of 5a0ecccca, then copy tests/test_k138_split_admission.py from the
fixed branch, build `all efsd tests/faults/efsd` and run the live test: the first removal must fail
EIO. The script adds no fix and no admission encoding; the placement trace the test greps for is
printed by the fixed branch only, so run the baseline with `python3 tests/test_k138_split_admission.py --no-placement`.
"""
from pathlib import Path
p = Path('src/server/raft_host.c')
s = p.read_text()
a = 'if (same) {\n            rc = pack_rmdir_cmd'
b = 'if (rc == EFS_OK)\n        rc = pack_unlink_cmd(cmd, &clen, parent, now_ns(), name, q);'
assert s.count(a) == s.count(b) == 1, 'not the pinned baseline'
s = s.replace(a, 'if (same) {\n#if EFS_FAULTS\n            host_fault_hold_file("EFS_FAULT_REMOVE_HOLD_ADMITTED_FILE");\n#endif\n            rc = pack_rmdir_cmd')
s = s.replace(b, '#if EFS_FAULTS\n    if (rc == EFS_OK)\n        host_fault_hold_file("EFS_FAULT_REMOVE_HOLD_ADMITTED_FILE");\n#endif\n' + b)
p.write_text(s)
print('K138 baseline: FIFO hook only; session/receipt behavior unchanged')
