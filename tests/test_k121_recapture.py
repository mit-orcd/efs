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

# The same rule for the unlink handlers (review of d979b3e5f: a capture and a pack repeated after the propose hold
# survived every test): each handler captures ONCE (host_ug_capture), packs the guard from that capture at most
# once per entry, and nothing re-captures or re-packs after the PROPOSE hold.
for fn, tag, hold_n in (('static void host_unlink_impl(', 'EFS_MD_CMD_UNLINK_GUARD', 1),
                        ('static void host_unlink_txn(', 'EFS_MD_CMD_DECIDE_GUARD', 1)):
    u = s.rindex(fn)
    ub = s[u:s.index('\n}\n', u)]
    assert ub.count('host_ug_capture(') == 1, (fn, ub.count('host_ug_capture('))
    assert ub.count('host_ug_pack(') == 1, (fn, ub.count('host_ug_pack('))
    assert ub.count('host_fault_hold_file("EFS_FAULT_UNLINK_HOLD_PROPOSE_FILE")') == hold_n
    cap, pack = ub.index('host_ug_capture('), ub.index('host_ug_pack(')
    hold = ub.index('host_fault_hold_file("EFS_FAULT_UNLINK_HOLD_PROPOSE_FILE")')
    assert cap < pack, (fn, 'the guard is packed from the capture')
    after = ub[hold:ub.index('host_ug_free(&ug);', hold)]   # up to the end of the attempt (the reply read after it is another read)
    assert 'host_ug_capture(' not in after and 'host_ug_pack(' not in after and 'host_read_inode' not in after and \
        'efs_meta_capture_lane_pins(' not in after and 'efs_meta_pin_row(' not in after, (fn, 'no read or pack after the hold')
    assert tag in ub
    if tag == 'EFS_MD_CMD_DECIDE_GUARD':
        # the verdict of the transaction path is the GUARDED decide, built from that capture: a plain DECIDE (dcmd NULL) would
        # commit without the compare. EXCL intents read the inode row fresh after capture, so they do not
        # protect a link between capture and PREPARE, nor an own-lane same-size overwrite (no inode-row change).
        # test_k121_unlink_link.py txn/captured kills this mutant with daemon state assertions.
        assert 'host_txn_commit_ex(h, &t, &parts, coord, &hint, gd, gn)' in ub and 'host_txn_commit_ex(h, &t, &parts, coord, &hint, NULL' not in ub
print("k121 one read (unlink): one capture, one pack, nothing re-read after the propose hold PASS")

# A malformed guard fails closed the same way in all three guarded applies (review of d979b3e5f, N3: the truncate answered PROTO,
# the other two UNSUPPORTED): the refusal that follows the unpack is UNSUPPORTED.
import re
for fn in ('static int apply_truncate_lazy_cmd(', 'static int apply_unlink_guard_cmd(', 'static int apply_decide_guard_cmd('):
    a = s.index(fn)
    ab = s[a:s.index('\n}\n', a)]
    m = re.search(r'efs_meta_pin_guard_unpack\([^;]*?\)\s*!=\s*EFS_OK[^\n]*\)\s*\n\s*return (EFS_ERR_\w+)', ab)
    assert m and m.group(1) == 'EFS_ERR_UNSUPPORTED', (fn, m and m.group(1))
print("k121 malformed guard: truncate, unlink and DECIDE guards all refuse with UNSUPPORTED PASS")

# U3: replacement content joins the SAME transaction as RENAME's namespace
# edits. This is source-order coverage, not the daemon-state late-order proof
# in test_k126_rename_guard.py (test-long).
a = s.index('void server_raft_host_rename_at(')
rb = s[a:s.index('\n}\n', a)]
# txnbatch: the PREPAREs are proposed by host_rename_txn_prepare, called after the pin: read its body in place of the call
hp = s.index('static int host_rename_txn_prepare(')
assert rb.count('rc = host_rename_txn_prepare(&rp);') == 1
rb = rb.replace('rc = host_rename_txn_prepare(&rp);', re.sub(r'\bc->', '', s[hp:s.index('\n}\n', hp)]))
assert rb.count('host_ug_capture_own(') == 1 and 'host_ug_capture(' not in rb
assert rb.count('host_ug_pack(') == 1
assert rb.index('host_ug_capture_own(') < rb.index('host_victim_check(')
hold = rb.index('host_fault_hold_file("EFS_FAULT_RENAME_HOLD_CAPTURED_FILE")')
lookup = rb.index('efs_meta_apply_lookup_tx(h->kv, new_parent, new_name')
for key in ('k_dst, kd', 'k_dloc, kdl'):
    assert rb.count('efs_txn_read(h->kv, ' + key) == 1
    assert rb.index('efs_txn_read(h->kv, ' + key) < lookup < hold
assert 'dloc_ver' not in rb and '&dver' not in rb
assert len(re.findall(r'dst_before, dst_bytes,\s*EFS_TXN_PUT', rb)) == 2
assert len(re.findall(r'dloc_before, dloc_bytes,\s*EFS_TXN_DEL', rb)) == 1
assert rb.index('dest_del_loc = 1;') < lookup
assert rb.index('host_ug_capture_own(') < hold < rb.index('host_ug_txid(')
assert rb.index('t = ug.txid;') < rb.index('host_dent_drop_prep(')
# K165: the victim is pinned right after the txid, step A (inode row and own lanes) then step B (the other group's lanes),
# before the first PREPARE of the loop; a refused pin drops every part.
assert rb.index('t = ug.txid;') < rb.index('host_ug_pin_victim(') < rb.index('host_ug_pin(') < rb.index('host_dent_drop_prep(')
assert rb.index('host_ug_pin(') < rb.index('host_drop_parts(') < rb.index('host_dent_drop_prep(')
assert rb.count('host_ug_pin(') == 1 and rb.count('host_ug_pin_victim(') == 1
assert rb.index('host_dent_drop_prep(') < rb.index('host_ug_pack(') < rb.index('host_txn_commit_ex(')
assert 'host_txn_commit_ex(h, &t, &parts, coord, &hint, gd, gn)' in rb
assert 'host_ug_capture_own(' not in rb[hold:]
assert rb.index('goto rename_done;') < rb.index('host_dent_drop_prep(')
assert rb.index('rename_done:') < rb.index('host_ug_free(&ug);')
print('k126 rename: captured victim, exact namespace images, participants and guarded decision ordered PASS (source only)')
