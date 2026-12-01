#!/usr/bin/env python3
"""python3 trace.py <copy of a built tree>: add the rename/unlink trace lines to the copy's src/server/raft_host.c
(evidence only; never the product tree). Then `make tests/faults/efsd` there and run force.py on it: the leader's log
says which step of the held rename returned what (lines `rn-trace:`). Fails if an anchor does not match exactly once."""
import sys
from pathlib import Path

p = Path(sys.argv[1]) / 'src/server/raft_host.c'
s = p.read_text()


def after(anchor, add, within=None):
    """Insert `add` after the single occurrence of anchor (searched from the line `within`, when given)."""
    global s
    lo = s.index(within) if within else 0
    hi = s.index('\n}\n', lo) if within else len(s)
    assert s[lo:hi].count(anchor) == 1, anchor
    at = lo + s[lo:hi].index(anchor) + len(anchor)
    s = s[:at] + add + s[at:]


def say(fmt, *args):
    return '\n    fprintf(stderr, "rn-trace: %s\\n", %s);' % (fmt, ', '.join(args))


RENAME = 'void server_raft_host_rename_at(efs_ino_t old_parent'
after('        rc = efs_meta_apply_get_inode(h->kv, ndent.ino, &nrow);',
      say('rename read the destination row ino=%llu rc=%d', '(unsigned long long)ndent.ino', 'rc'), RENAME)
after('        rc = host_ug_capture_own(h, &ug, &nrow, &hint,\n                                 rcov, 1);',
      say('rename capture of the destination rc=%d', 'rc'), RENAME)
after('        rc = host_victim_check(h, v, vic_ino, xist ? nrow.generation : vic_gen, xist ? &nrow : NULL, &hint,\n'
      '                               rcov);', say('rename victim check rc=%d', 'rc'), RENAME)
after('rename_done:', say('rename_done rc=%d (EFS_ERR_NOT_FOUND=%d)', 'rc', 'EFS_ERR_NOT_FOUND'), RENAME)
CAPTURE = 'static int host_ug_capture_own(struct efs_raft_host *h, struct host_ug *u,'
after('    rc = host_read_inode_lanes_reuse(h, row->ino, hint, &covered);',
      say('capture: lane ReadIndex ino=%llu rc=%d', '(unsigned long long)row->ino', 'rc'), CAPTURE)
after('        rc = efs_meta_capture_lane_pins_own(h->kv, row->ino, host_txn_coord, h, u->plan, own);',
      '\n        ;' + say('capture: lane pins of the row rc=%d', 'rc'), CAPTURE)
UNLINK = 'void server_raft_host_unlink(efs_ino_t parent'
after('    host_unlink_impl(parent, name, is_dir, q, v, out);',
      say('unlink answered name=%s status=%d', 'name', 'out->status'), UNLINK)
p.write_text(s)
print('traced', p)
