# K664: what apply refuses when a command was built from a half-written store

For [the K664 design](k664-design-20261230.md). Read from source at `54b98b95b5` by a helper agent; only the lane sweep
row was checked a second time. "Unchecked" means apply does not compare the value with replicated rows. No run stands
behind any row. Not read by the helper: the pack and ticket-state decoders, `efs_txn_prepare_excl_batch`,
`efs_meta_execute_append` and the helpers its rows mark "not read".

## Who proposes the deletes that apply does not check

Found by where each tag is written in `src/`; the rows each pass reads before proposing were not traced.

| Command | Proposer | What stands before the propose |
|---|---|---|
| `LANE_SWEEP_MULTI` | GC thread reap pass; `host_pack_sweep_next` (`SWEEP_NEXT`) | led group only; a served `SWEEP_NEXT` is marked, and looked at only if it carries a stamp |
| `REAP_MULTI`, `TRUNC_SWEEP`, `GC_ACK`, `PUT_ORPHAN_ACK` | GC thread (`host_gc_trunc_pass`, `host_gc_ack_flush`, `put_orphan_ack_propose`, the reap batch) | led group only |
| `DROP` | `host_drop_parts`, `host_txn_recover_one` | recovery: `host_leads()`; inside a request: that request's look |
| `PACK_CANCEL` | `packer.c` | leader of the group only |
| `PUT_TICKET_SETTLE`, `_BATCH` | the mount (`inode_rpc.c`), from its own uploads | no server row chooses it |
| session `COLLECT`, `FENCE_LOC` | `session_revoke.c` | not read |
| session `LEASE_LOCK_BATCH` | the session cleanup batch in `raft_host.c` | not read |

**Open:** the daemon's passes carry no stamp, so there is no look before their proposals. "Led group only" keeps the
led group's rows whole; it is not a cover for a row of the other group, whose replica here may be importing. That is the
not-checked case under "The server's own readers" in the design page.

## Per command

How a refusal lands (host_apply): for most tags the rc is only the proposer's verdict and the entry is consumed; IO, NOMEM, UNSUPPORTED, TXN_FULL, TXN_VALUE are not consumed (the last three and STORE halt). "Unchecked" means apply does not compare it with replicated rows; whether the proposer got it from a row, a client or a clock was not traced.

| Command | Apply function | What apply compares or refuses | Taken from the proposer WITHOUT a check |
|---|---|---|---|
| CREATE (file/symlink/mkdir) | apply_create_cmd -> create_file_batch / mkdir_batch | Parent row read: DIR (INVAL); layout shard STALE; txn BUSY; name EEXIST; opid replay; session; hinted ino reused only if free (alloc_hint_or_next) | uid, gid, mode, now, symlink target, want layout (only via shard match) |
| CREATE with F_PARENT (captured) | create_file_batch | Parent row NOT read. group/ino-shard shape (INVAL), name EEXIST, txn BUSY, session, free ino | UNCHECKED parent generation, mtime_gen, dir-ness and HASHED layout; they stamp the dir lane row |
| CREATE_REFUSAL | efs_meta_apply_create_refusal | opid replay returns old reply; efs_session_accept (UNREGISTERED/FENCED); efs_txn_opid_busy; EBUSY if no receipt | UNCHECKED verdict (EEXIST/STALE/EOVERFLOW): recorded as the op's answer, parent/name never read |
| UNLINK | apply_unlink_cmd -> unlink_batch | Name/inode re-read: group BUSY; ENOENT/EISDIR; txn BUSY; lease/pin/delegation decide delete vs orphan; opid replay | now; admitted shard (only group and range checked) |
| UNLINK_GUARD | apply_unlink_guard_cmd -> unlink_batch | dentry ino==guard ino, REG, nlink==1, efs_meta_pin_compare (inode digest, own lane seqs): STALE; existing decision wins; ABORT on refusal | now, admitted; txid and participant list (only the count limit is checked on this path) |
| DECIDE_GUARD | efs_meta_apply_decide_guarded | coordinator==ino shard (INVAL); existing decision wins; else efs_meta_pin_compare: STALE and writes ABORT | nothing besides which ino/pin to compare; parts checked by efs_txn_parts_valid + coordinator |
| RMDIR | efs_meta_apply_rmdir_group_admitted -> rmdir_admitted | Re-read: groups BUSY; DIR and not root INVAL; dir_empty_now; dir_txn_busy; lease BUSY; parent nlink>=3 (PROTO); opid replay | now; admitted shard (group/range only) |
| SETATTR | efs_meta_apply_setattr | session; opid replay; row exists; expect_gen only if non-zero (STALE); delegation barrier/unbarred | mode/uid/gid, now; expect_gen==0 skips the generation check |
| XATTR | efs_meta_apply_xattr_op | opid replay; row exists (ENOENT recorded); CREATE/REPLACE vs current blob (EEXIST/ENODATA) | now; no inode generation in the command, so none checked |
| UTIMENS (inode form) | efs_meta_apply_utimens | session, opid replay, expect_gen if non-zero (STALE), delegation, mtime_gen not older than row | UNCHECKED refusal (INVAL/ENOENT recorded as the answer); times, now; mtime_gen may only be newer |
| UTIMENS (lane_bits form) | efs_meta_apply_utimens -> fence_lane_bits | Inode row NOT read; no session check; lane row absent: skipped; only raises lane mtime_gen (STALE swallowed to OK) | UNCHECKED expect_gen (keys only), lane_bits (lanes left out stay old), mtime_gen |
| TRUNCATE | efs_meta_apply_truncate_guarded -> truncate_lazy_inner | gen, content_epoch, base_size STALE; pin pinned BUSY; delegation/barrier STALE; pin compare; open appends BUSY; session; receipt replay | new size, mtime_ns; if the decision already says COMMIT the pin compare is skipped |
| ACTIVATE_LANE | efs_meta_apply_activate_lanes_at | session; missing inode: OK no-op; mask already set: OK; else content_epoch==expected (STALE) | UNCHECKED lane mask; no inode generation in the command |
| BOOTSTRAP_LANE | efs_meta_apply_bootstrap_lane | Only lane row: absent = created; else lane_adopt raises fenced_epoch only (older: OK no-op). Inode never read | UNCHECKED ino generation, epoch (a high epoch is installed and zeroes max_end) |
| TRUNC_SWEEP | efs_meta_apply_trunc_sweep | History shape, last entry==target (INVAL); target<lane sweep_target: no-op; staged publish below: waits; txn rows stop | UNCHECKED gen, fence history snapshot, chunk size: they pick which chunk bytes are dropped and GC'd; inode never read |
| SWEEP_DONE | efs_meta_apply_sweep_done | inode gen (else OK no-op), lanes & active_lanes, target present in history | UNCHECKED claim that those lanes are swept (lets RETIRE drop the fence) |
| RETIRE | efs_meta_apply_retire | all active lanes done in target entry (INVAL); unknown target: no-op; gone/other gen: removes matching pending marker | nothing further (relies on SWEEP_DONE bits) |
| DIR BEGIN/MIGRATE/FINISH | apply_dir_cmd -> efs_meta_dir_* | Own rows: DIR, layout LOCAL/SPLITTING, entry txn BUSY, FINISH needs no old entries/intents. NOT_FOUND/INVAL/BUSY swallowed to OK | only the dir ino and the step (proposer's decision to split) |
| PUBLISH | host_apply_dispatch | Always EFS_ERR_UNSUPPORTED (halts) | none |
| PUBLICATION | apply_one_publish -> efs_meta_apply_publish -> publish_inner_as | session; receipt replay; delegation; inode gen/epoch or lane authority STALE; chunk gen CAS STALE; late image; fold list; appends BUSY. ENOENT->OK | new_size, now, nodes, checksums, candidate_gen, missing_mask; lane_local: inode_gen/mtime_gen; unconditional flag skips base CAS |
| REPORT_PUBLISH | apply_report_publish_cmd -> publish_ticketed | session; delegation; ticket must be ADMITTED (STALE); same CAS/epoch checks as PUBLICATION; lane_local needs lane row (BUSY) | same as PUBLICATION; lane_local takes mtime_gen from command; UNCHECKED REJECT_GONE: rejects ticket, no inode look |
| REPORT_APPEND | apply_report_append_cmd | host_report_append_decode (not read), then REPORT_PUBLISH, then the APPEND_COMPLETE_ATOMIC checks | as REPORT_PUBLISH |
| PUBLICATION_ADMIT | efs_meta_apply_publication_admit | session; existing receipt (RETIRED: STALE; else OK); receipt cap BUSY | publication image (only its digest is stored) |
| PUBLICATION_RETIRE | efs_meta_apply_publication_retire | session; below floor: OK; result must exist and not PENDING (BUSY); oldest first (BUSY) | none found |
| PUT_TICKET_ADMIT / _BATCH | efs_put_ticket_admit | session; existing ticket not ADMITTED: STALE; stamp = lane seq read at apply. Batch: non-IO refusals swallowed to OK | ticket fields (inode_gen, ci, members, length): inode never read |
| PUT_TICKET_SETTLE / _BATCH | efs_put_ticket_settle / _reject_only | session; absent: inserts REJECTED; ADMITTED->REJECTED; retire only the stream head (BUSY). Errors swallowed to OK | UNCHECKED choice of ticket: an ADMITTED put is rejected on the proposer's say |
| PUT_TICKET_DRAIN | efs_put_ticket_drain | efs_session_local_revoked must pass; tickets picked from the stream at apply | only stream (shard, uuid, epoch) |
| PUT_ORPHAN_ACK | efs_put_ticket_orphan_ack | stored orphan value must match the ticket (PROTO); absent+not retired: NOT_FOUND. Swallowed to OK | UNCHECKED fragment bits: all set deletes the orphan row |
| APPEND_CATCHUP | efs_meta_apply_append_catchup | inode gen+content_epoch STALE; REG; session; txn BUSY; only the session's OPEN reservations | UNCHECKED published EOF: reservations up to it become DONE/COMPLETED |
| APPEND_ATOMIC | apply_append_atomic_cmd -> efs_meta_apply_append_atomic | session; each image's old value byte-equal (STALE), txn BUSY; receipt recomputed; replay by receipt | UNCHECKED new values, the set of images and offset (append_atomic_shape checks one shard, PUT, sizes only) |
| APPEND_COMPLETE_ATOMIC | efs_meta_apply_append_complete_atomic | session; gen+content_epoch STALE; reservation bytes compared (STALE); all lanes local with rows (BUSY) | none found |
| APPEND_PRUNE_ATOMIC | efs_meta_apply_append_prune_atomic | gen+content_epoch STALE; rows to prune are chosen at apply (prune_capture) | none |
| EXPIRY_RENEW | efs_meta_apply_expiry_renew | gen STALE; nlink; txn BUSY; record revision CAS STALE; same group; efs_expiry_renew with policy (not read) | UNCHECKED caller uid, leader now, deadline (deadline judged by efs_expiry_renew: not read) |
| EXPIRY_SWITCH | efs_expiry_switch_apply | version CAS STALE | enabled bit |
| QUERY_POLICY | efs_query_policy_apply | mask bits INVAL; version CAS STALE | mask |
| MKFS | efs_meta_apply_mkfs + membership_record | root row exists: OK no-op; membership KEEP_FIRST | now, salt, uid, gid, membership (when rows absent) |
| SALT | efs_meta_apply_membership_record + salt_record | stored membership must be prefix-compatible (FENCED); stored salt must equal (PROTO, no halt); absent: written | UNCHECKED membership and salt when the anchor has none |
| MEMBERS | efs_meta_apply_membership_record | group 0 (INVAL); stored record required (UNFORMED); extends by at most one (FENCED); older: OK | none beyond the new member |
| CLOSE_STEP | efs_close_step_apply | marker bytes == identity (STALE; absent OK); lease BUSY; RETIRE also: no locks, reservations or cursor (BUSY) | none (phase only) |
| ORPHAN_REAP | efs_meta_apply_orphan_reclaim | inode gen and nlink==0 -> reclaim (lease/pin BUSY); else delete orphan row only if its gen matches (STALE) | none |
| REAP_MULTI | efs_meta_apply_reap_batch | key shape/ino (INVAL); live inode or other gen: reap_done only; lease BUSY; left rows BUSY. Non-IO errors swallowed | UNCHECKED key list: named reservation/receipt rows are deleted without reading their state |
| LANE_SWEEP_MULTI | efs_meta_apply_lane_sweep_reaped -> lane_sweep_batch | index belongs to lane, ascending (INVAL); rows left: BUSY. No inode or reap-row check. count>1 swallows errors | UNCHECKED ino, gen, lane, indices: chunk rows (and empty lane row) deleted with NO GC queued |
| GC_ACK | efs_meta_apply_gc_ack -> gc_ack_apply | lane/frag range; absent GC row: skip | UNCHECKED fragment acks: all set deletes the GC row |
| DEGRADED_CLEAR | efs_meta_apply_degraded_clear | mark deleted only if inode_gen, mask, nodes, sums equal; rebuilt: chunk row liveness decides GC | rebuilt flag; if object not live and no GC row, writes one from command nodes/sums |
| DEGRADED_MARK | efs_meta_apply_degraded_mark | object live in chunk row (NOT_FOUND); node at fragment equals (STALE); other mask STALE | the claim that the fragment is not durable |
| RECOVERY_MARK | efs_meta_apply_recovery_mark | object live with same nodes/sums (NOT_FOUND/PROTO); other mask STALE | the claim that the fragment is missing |
| PACK_ADMIT | efs_meta_apply_pack_admit | shape: ACTIVE, all pending; existing object digests equal (EEXIST) else kept | UNCHECKED object contents (nodes, checksums, refs): no file rows read |
| PACK_SWITCH | efs_meta_apply_pack_switch | object ACTIVE (STALE); per member: PENDING, gen, nlink, no lease, row digest, epoch; else member cancelled | member list (each verified) |
| PACK_CANCEL | efs_meta_apply_pack_cancel | phase ACTIVE else no-op | UNCHECKED decision to cancel every PENDING member |
| PACK_RETIRE | efs_meta_apply_pack_retire | missing: skip; phase ACTIVE: skip | none beyond id/gen list |
| PACK_UNINDEX | efs_meta_apply_pack_unindex | candidate value inode_gen and stamp equal, else skip | none |
| PACK_INDEX | efs_meta_apply_pack_index | range checks only; no rows read | UNCHECKED candidate items, next_shard cursor and done flag (a skipped shard stays unindexed) |
| PACK_DEGRADED | efs_meta_apply_pack_degraded | MARK needs ACTIVE (STALE); CLEAR/RETIRE need mask==stored; RETIRE: no live/pending | mask and reason |
| LOCK grant / wait-grant / release | efs_lock_grant / _wait_grant / _release | receipt replay; check_gen (STALE); session (grant); conflicts EAGAIN; ENOLCK cap | owner, range, order (client inputs) |
| LOCK ident-refusal / wait-cancel | efs_lock_refuse / _wait_cancel -> lock_refuse | receipt replay only | UNCHECKED EAGAIN verdict recorded; lock rows and generation not read here (lock_complete not read) |
| SESSION CREATE | efs_session_create | exists: OK no-op | epoch |
| SESSION REGISTER | efs_session_register | owner row state and epoch (STALE/BUSY) | shard |
| SESSION REGISTER_ESTABLISH | efs_session_register_establish | owner ACTIVE, epoch equal, local floors (STALE); txn BUSY | none found |
| SESSION ESTABLISH | efs_session_establish | epoch < reject_below: STALE | UNCHECKED epoch against the owner record |
| SESSION DELEG_MIRROR | efs_delegation_mirror_apply | revision not newer: must be equal (STALE) | UNCHECKED rights bytes at a newer revision |
| SESSION DELEG_SYNC | efs_delegation_mirror_apply | revision and rights equal (STALE, swallowed) | none |
| SESSION DELEGATE | efs_delegation_apply_attrs | mirror_pending BUSY; revision CAS STALE; session; phase/owner/barrier rules; pins | action and its detail/mtime (mount inputs) |
| SESSION BEGIN | efs_session_begin_fence | owner row read; already FENCING: OK | decision to fence the uuid |
| SESSION FENCE_LOC | efs_session_fence_local | range only; reject_below only rises | UNCHECKED fence epoch; also deletes epoch-1 opid/edge/wait rows |
| SESSION ACK | efs_session_ack_fence_word | epoch == record (STALE); only touched bits | UNCHECKED claim that those shards fenced |
| SESSION FINISH | finish_fence | epoch equal when sent (short form: none); touched covered by acked (BUSY) | the short form carries no epoch |
| SESSION COLLECT | efs_session_collect | established==epoch else no-op; txn BUSY: skipped | UNCHECKED ack_op/ack_wait: receipts below them are deleted, floor rises |
| SESSION LEASE_LOCK_BATCH | efs_session_cleanup_apply | reject_below>epoch (BUSY); key belongs to uuid/epoch; txn BUSY | UNCHECKED which keys (a short list leaves rows) |
| SESSION HOLD | efs_lease_hold_apply | opid replay; gen (STALE/ENOENT); DIR INVAL; open guard; txn BUSY | gen==0 records ENOENT without reading |
| SESSION LEASE_OPEN | efs_lease_open | gen STALE; session; open guard; sequenced STALE | none found |
| SESSION LEASE_CLOSE | host_lease_close_guard + efs_lease_close | close-step key BUSY; sequenced STALE; effects skip other gen | none found |
| SESSION LEASE_EDGE_DEFERRED | efs_lease_guarded_edge_deferred | session; seq window/floor STALE; pending token; gen on open | ino/gen on close (only keys the lease row) |
| SESSION RECLAIM | efs_meta_apply_reclaim | nlink==0, no lease, not pinned (BUSY) | none |
| PREPARE EXCL | efs_txn_prepare_excl | key version == expected (STALE); other intent/guard/reduce BUSY | UNCHECKED new value |
| PREPARE EXCL_VALUE(_ONCE) | efs_txn_prepare_excl_value | old bytes equal (STALE); BUSY; APPEND_RSV new check; ONCE: no decision yet (STALE) | UNCHECKED new value / delete |
| PREPARE ALLOC_INODE | efs_meta_apply_alloc_prepare | next ino computed from apply-time rows; key shape | none |
| PREPARE CONTENT_FENCE | efs_meta_prepare_content_fence | pins; inode gen/epoch/lanes/size, or lane epoch+seq (STALE); parts cover lanes | new size, now |
| PREPARE LANE_BOOTSTRAP | efs_meta_apply_lane_bootstrap | inode form: row fields+history equal (STALE). lane form: lane seq/epoch equal; empty lane | lane form UNCHECKED: history (replaces stored), authority_epoch, chunk_size, mtime_gen if newer |
| PREPARE PUBLISH | efs_meta_apply_publication_stage | chunk key: session, ticket state, dry publish checks. inode pin: pub_pin_prepare not read | as PUBLICATION; inode pin: not read |
| PREPARE GUARD / GUARD_VALUE(_ONCE) | efs_txn_prepare_guard / _guard_value | version or value equal (STALE); BUSY; ONCE: no decision (STALE) | nothing written from the proposer besides the guard |
| PREPARE REDUCE / INO / ADD | efs_txn_prepare_reduce / _ino_delta / _add | key kind; BUSY on intent/guard; INO: inode exists (NOT_FOUND) | UNCHECKED delta/stamps, folded at RESOLVE |
| PREPARE REDUCE_OPID(_ONCE) | efs_txn_prepare_opid | opid shape; pend cap BUSY; efs_session_prepare_namespace (not read) | UNCHECKED recorded reply |
| DECIDE | efs_txn_decide_parts | existing decision: same OK, different PROTO | UNCHECKED decision and participant list; no intents looked at |
| RESOLVE | efs_meta_apply_txn_resolve -> efs_txn_resolve | acts on stored intents of txid; staged publish re-runs publish checks. No decision-row lookup | UNCHECKED commit/abort decision |
| DROP | efs_txn_drop | only rows carrying the txid; no decision lookup | UNCHECKED claim the txn is dead |
| TXN_RETIRE | efs_meta_apply_txn_retire -> efs_txn_retire | decision row (live or retired) must exist (NOT_FOUND) | UNCHECKED claim every RESOLVE applied; now_ns (expires tombstones) |
| TXN_BATCH | apply_txn_batch_cmd | txn_batch_frame_check (not read), foreign group INVAL; each item as above | as the items |
