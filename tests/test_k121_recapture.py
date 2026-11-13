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

# One read (review of stages 2 and 3): the capture of the state the entry compares is taken ONCE, before
# the caller's tuple is checked, and the entry is built from the captured row, so no read separates the check
# from the build. A capture after the check (the reviewer's hold between them cut acknowledged bytes in 4 of 4
# runs) or a second capture fails here; tests/test_k121_late_entry.py holds the handler at three points.
lb = b[:b.index('free(plan);')]  # the attempt loop only (the reply read after it is another read)
assert lb.count('efs_meta_capture_lane_pins(') == 1, lb.count('efs_meta_capture_lane_pins(')
assert lb.count('efs_meta_apply_get_inode_tx(') == 1 and lb.count('efs_meta_apply_getattr_rev(') == 1
assert lb.index('efs_meta_capture_lane_pins(') < lb.index('efs_meta_apply_getattr_rev(') < lb.index('efs_meta_apply_truncate_precond('), 'capture first, check last'
assert lb.index('efs_meta_pin_row(&plan->cmp, &row)') < lb.index('efs_meta_apply_truncate_precond('), 'the row is the captured one'
assert lb.index('efs_meta_apply_truncate_precond(') < lb.index('t.expect_epoch = row.content_epoch;'), 'the entry is built after the check'
print("k121 one read: the capture precedes the check and the entry is built from it PASS")

# Apply side: the committed entry reaches the guarded apply (session check, compare, decision row), never the bare one.
a = s.index('static int apply_truncate_lazy_cmd(')
ab = s[a:s.index('\n}\n', a)]
assert 'efs_meta_apply_truncate_guarded(' in ab and 'efs_meta_apply_truncate_checked(' not in ab and 'efs_meta_apply_truncate_lazy(' not in ab
print("k121 apply: truncate entries apply through the session check PASS")
