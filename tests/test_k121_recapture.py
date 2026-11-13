#!/usr/bin/env python3
"""K121 round 3: every host_truncate_lazy attempt that reaches the precondition
must run it after a ReadIndex of that attempt for both groups. The behaviour is
asserted by tests/test_truncate_read_reuse.py (the production function with
stubbed hooks: one ReadIndex per group on a single attempt, two after a retry).
This source-order check adds what that harness cannot see: that `covered = 0;`
starts the attempt before the first host_read_index and so precedes the lane
read and the precondition, and (below) that the apply goes through the
session-checked wrapper. Without the clear, or with the clear placed after
the read, it fails; so does the stub test's retry count for the first."""
import csrc
s = csrc.module('raft_host')
f = s.index('static void host_truncate_lazy(')
body = s[f:s.index('\n}\n', f)]
loop = body.index('for (int attempt = 0;')
b = body[loop:]
order = ['covered = 0;', 'host_read_index(h, g, &hint)', 'host_read_inode_lanes_reuse(h, ino, &hint, &covered)',
         'efs_meta_apply_truncate_precond(']
pos = [b.index(x) for x in order]
assert pos == sorted(pos), (order, pos)
assert b.count("covered = 0;") == 1, b.count("covered = 0;")
print("k121 recapture: ReadIndex of every attempt precedes the precondition PASS")

# Apply side: the committed entry reaches the guarded apply (session check, compare, decision row), never the bare one.
a = s.index('static int apply_truncate_lazy_cmd(')
ab = s[a:s.index('\n}\n', a)]
assert 'efs_meta_apply_truncate_guarded(' in ab and 'efs_meta_apply_truncate_checked(' not in ab and 'efs_meta_apply_truncate_lazy(' not in ab
print("k121 apply: truncate entries apply through the session check PASS")
