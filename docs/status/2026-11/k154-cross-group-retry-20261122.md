# K154: a retried remove must see its first copy's receipt in the other group (design, Task X3)

**Status: DESIGN ONLY, no product code. Recommendation: (a), the gate probes the parent's shard P also when the
name's dentry shard is in the other group. It costs one local key read, no cross-group round.**
Evidence that the bug is real: [K138 page](k138-split-race-20261121.md#k154-live-confirmation-and-fix-design) and
`tests/test_k154_foreign_retry.py` (re-created file removed, 4 of 4 cross-group runs on the K138 branch, and 4 of 4 on devel
`8f2ac6540`, see [Reproducer](#reproducer)).

## What is already true at the gate

`host_unlink_impl` and `server_raft_host_rmdir` both (1) refuse to run unless this host hosts the parent's group
`pg`, (2) run `host_read_index` on `pg` before reading the parent row, (3) read-index the dentry group `dg` too
when it differs, and (4) admit the session on `dsh` with both groups in the coverage mask. So at the moment
`host_remove_replay` runs, the leader's applied state of **both** groups is read-index covered. Receipts are
ordinary rows in the group that applied the first copy, replicated on every member of that group.

## Options

| | How the gate knows | Cost on a first-attempt remove | Verdict |
|---|---|---|---|
| (a) probe P when `group(P) != group(dsh)` | The parent row: `layout != LOCAL` (the first split step sets `layout_epoch` to 1 and the layout to SPLITTING). In LOCAL, `dsh == P`. The gate cannot know when the first copy was recorded (the op-id carries no epoch), so it probes whenever the name is cross-group. | One local point read of the session's window row on P (a miss for a first attempt). No ReadIndex, no leader hop: P's group is already fenced. Only cross-group removes in a HASHED/SPLITTING directory pay it. | **Recommended.** Not measured yet: to be measured with `scripts/evidence/k138/remove_cost.py`, 4 alternating pairs. |
| (b) the split carries the receipts | The split moves nothing today; windows are per session and shard, keyed by seq, with no index by directory | A cross-group copy of unknown rows on every split, or a scan of every session's window on P | Rejected: cost on every split, and the set to copy is not defined. |
| (c) refuse a resend and make the client re-resolve | Needs a resend mark or a seq-versus-split comparison; neither exists (seq and `layout_epoch` are unrelated counters) | None on the first attempt, but it cannot tell a resend of a committed remove from a first attempt | Rejected: if it answers a retryable verdict, the client re-resolves and resends the same op-id; the application then sees either an endless retry or, if the client mints a new op-id, the re-created file removed. It is unsound without the receipt. |

## Design of (a)

- **State and who decides.** No new state. The receipt row is what the first copy's apply wrote in group A's
  replicated log. The gate on the leader reads it under the `pg` ReadIndex it already ran; a hit short-circuits
  before any lookup and answers the recorded reply (`host_opid_reply_ino` as today). Members of group B take no
  part in that decision. A miss proceeds exactly as today, and the removal itself is still decided and applied
  through the replicated transaction, so every member applies the same thing.
- **Code.** `host_remove_replay` (shared by the unlink and rmdir gates) also probes `efs_kv_inode_shard(parent)`
  when its group differs from `dsh`'s. UNREGISTERED on P is a miss (the session never recorded there). FENCED
  and other errors stay errors. The apply-side probe (`efs_meta_apply_remove_probe`) stays group-local: a
  single-entry apply never spans groups.
- **A window collected by a fence.** A receipt is reclaimed only when its seq is acked (the client acks below its
  lowest in-flight seq, so a live retry never targets one) or when the session was revoked globally and the shard
  floor passed (the D31 collector). In the second case the retry's own admission on `dsh` answers FENCED before
  the probe; if P alone reports FENCED the probe returns it as an error. No case lets a collected receipt look
  like "no first copy".
- **rmdir.** The same function and the same fences (`server_raft_host_rmdir` admits with the `pg|dg` coverage
  mask and calls `host_remove_replay`), so the same change covers it. The rmdir transaction has no probe of its
  own either. The reproducer has an rmdir mode.
- **Residual race (not closed by the gate probe alone).** A first copy still in flight on P while the retry
  passes the gate on a miss. The retry then records its receipt on `dsh`; the late first copy applies on P, whose
  group no longer holds the name, and is refused or finds nothing; it cannot remove the re-created name because
  the name is no longer in its group. Full atomicity would put an absent-check of P's receipt into the retry's
  transaction as a participant; that is a larger change and is not part of this design. (This paragraph is
  reasoning from the code, not tested.)
- **Tests planned.** The live reproducer flips to PASS; a unit test with receipt on P and the retry admitted on a
  foreign-group `dsh` (the existing `foreign_group_receipt_miss` flips from miss to hit); a mutant that drops the
  P probe must fail both; a cost run on the first-attempt path.

## Reproducer

`tests/test_k154_foreign_retry.py [cross|same] [unlink|rmdir]`: three TCP members, `place_leaders(1)`; the
caller's client carries `EFS_FAULT_UNLINK_REPLY_LOST_FILE` (`client/inode_rpc.c`), which parks the committed
reply on a FIFO and then loses it so the ordinary RPC loop resends the same op-id. While it is parked, a second
mount creates 16 files (with `EFS_FAULT_DIR_SPREAD_MIN=4`, a real LOCAL to HASHED split) and re-creates the
name. Placement: the group of a shard is its parity (`efs_raft_shard_group`); a HASHED name's shard is
`parent shard + lane * odd stride` (`efs_kv_lane_shard`), so its parity is the parent's xor the lane's: the test
picks an odd-lane name for the other group and an even-lane name for the control (the control survives, the cross
name is removed). Barriers
are the `.held` marker and the DSEQ rows of both groups, no timer.

Devel baseline (tree `8f2ac6540` plus only the client hook of `inode_rpc.c` and the test, node9900, logs
`k154dev-*.log`, `SHA256SUMS` in `~/efs-artifacts/x3-k138-20261121/`): cross-group unlink 3 of 3 and cross-group
rmdir 1 of 1 REMOVED the re-created name (the retry returns 0); same-group unlink control SURVIVED. Rerun:
`make tests/faults/symlink-replay-client tests/faults/efsd`, then
`python3 tests/test_k154_foreign_retry.py cross unlink` (exit 1 while K154 is open).
