#!/usr/bin/env python3
"""python3 trace.py <copy of a built tree>: add the rename/unlink trace lines to the copy's src/server/raft_host.c
(evidence only; never the product tree). Then `make tests/faults/efsd` there and run force.py on it: the leader's log
says which step of the held rename returned what (lines `rn-trace:`). For suite.py, `make efsd` there. Besides the named
lines, every `rc = ...` in the rename handler, the destination capture and the victim check prints its line number when it
yields EFS_ERR_NOT_FOUND (many such answers are normal: the failed rename's are those between its begin and its
rename_done). Fails if an anchor does not match exactly once."""
import re, sys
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
after('rename_done:', say('rename_done t=%lx rc=%d', '(unsigned long)pthread_self()', 'rc'), RENAME)
CAPTURE = 'static int host_ug_capture_own(struct efs_raft_host *h, struct host_ug *u,'
after('    rc = host_read_inode_lanes_reuse(h, row->ino, hint, &covered);',
      say('capture: lane ReadIndex ino=%llu rc=%d', '(unsigned long long)row->ino', 'rc'), CAPTURE)
after('        rc = efs_meta_capture_lane_pins_own(h->kv, row->ino, host_txn_coord, h, u->plan, own);',
      '\n        ;' + say('capture: lane pins of the row rc=%d', 'rc'), CAPTURE)
UNLINK = 'void server_raft_host_unlink(efs_ino_t parent'
CALL = '    host_unlink_impl(parent, name, is_dir, q, v, out);'
after(CALL, say('unlink answered parent=%llu name=%s status=%d', '(unsigned long long)parent', 'name ? name : ""',
                'out->status'), UNLINK)
assert s.count(CALL) == 1
s = s.replace(CALL, say('unlink begin parent=%llu name=%s', '(unsigned long long)parent', 'name ? name : ""')[1:] +
              '\n' + CALL)
after('    memset(out, 0, sizeof(*out));',
      say('rename begin t=%lx %llu/%s -> %llu/%s', '(unsigned long)pthread_self()', '(unsigned long long)old_parent',
          'old_name ? old_name : ""', '(unsigned long long)new_parent', 'new_name ? new_name : ""'), RENAME)
watched = 0
for name in (CAPTURE.replace('static int host_ug_capture_own', 'static int host_victim_check').split(',')[0], CAPTURE,
             RENAME):
    lo = s.index(name)
    hi = s.index('\n}\n', lo)
    body, n = re.subn(r'(?m)^([ \t]*(?:if\s*\([^()\n]*\)\s*)?(?:int[ \t]+)?(?:x?rc|admitted)\s*=(?!=)\s*)([^;{}"]+);', r'\1RN_T(\2);', s[lo:hi])
    assert n, name
    watched += n
    s = s[:lo] + body + s[hi:]
MACRO = ('#define RN_T(e) __extension__({ int rn_ = (e); if (rn_ == EFS_ERR_NOT_FOUND) fprintf(stderr, '
         '"rn-trace: t=%lx line %d %s got -3\\n", (unsigned long)pthread_self(), __LINE__, __func__); rn_; })\n')
at = s.index('static int host_victim_check(struct efs_raft_host *h')
s = s[:at] + MACRO + s[at:]
p.write_text(s)
print('traced', p, watched, 'assignments watched')
