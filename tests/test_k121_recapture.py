#!/usr/bin/env python3
"""K121 round 3: every host_truncate_lazy attempt that reaches the precondition
must run it after a ReadIndex of that attempt for both groups. No unit harness
can stage a BUSY recapture, so this is a source-order check on the real
function: inside the attempt loop `covered = 0;` precedes the first
host_read_index, which precedes the lane read and the precondition."""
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

# Apply side: the committed entry reaches the session-checked apply, never the bare one.
a = s.index('static int apply_truncate_lazy_cmd(')
ab = s[a:s.index('\n}\n', a)]
assert 'efs_meta_apply_truncate_checked(' in ab and 'efs_meta_apply_truncate_lazy(' not in ab
print("k121 apply: truncate entries apply through the session check PASS")
