# K154: a retried remove must see its first copy's receipt in the other group (Task X3)

**Status: option (a) IMPLEMENTED on the K138 branch (commit `27fead2ba`, tests and wiring after it). The reproducer
`tests/test_k154_foreign_retry.py` removes the re-created name on devel (cross-group unlink, unlink with a transaction first
copy, rmdir) and leaves it on the branch; a mutant without the probe removes it again. Cost of the new probe: within noise
(see [Cost](#cost-requirement-4)). The transaction-first-copy hole raised in review is NOT real; the deciding lines are in
[the transaction path](#a-first-copy-that-is-still-uncommitted-requirement-2). K row: coordinator.**
The page below keeps the design as decided.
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
- **A first copy still in flight.** See [the section below](#a-first-copy-that-is-still-uncommitted-requirement-2): the
  gate's read of P also sees a PREPAREd receipt, so a transaction first copy is covered too.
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
are the client's stderr line `test-unlink-reply-parked` (`Mount.wait_log`) and the DSEQ rows of both groups, no timer.

Devel baseline (tree `8f2ac6540` plus only the client hook of `inode_rpc.c` and the test, node9900, logs
`k154dev-*.log`, `SHA256SUMS` in `~/efs-artifacts/x3-k138-20261121/`): cross-group unlink 3 of 3 and cross-group
rmdir 1 of 1 REMOVED the re-created name (the retry returns 0); same-group unlink control SURVIVED. Rerun:
`make tests/faults/symlink-replay-client tests/faults/efsd`, then
`python3 tests/test_k154_foreign_retry.py cross unlink` (exit 1 on a tree without the K154 fix).

## Results

Branch tree `27fead2ba` (code) for the reproducer, mutant and cost; `a76815328`/`d170acdd5` (tests only after it) for the
unit and gate runs. Host node9900, logs `k154f-*.log` and `g-*.log` in `~/efs-artifacts/x3-k138-20261121/`, `SHA256SUMS`.

| Check | Result |
|---|---|
| `tests/test_k154_foreign_retry.py` on devel `8f2ac6540` (+ hook, test) | cross unlink 3 of 3 and rmdir 1 of 1 REMOVED the re-created name (exit 1) |
| same on the branch | cross unlink 3 of 3, cross rmdir 1, same-group unlink and rmdir: SURVIVED (exit 0) |
| mutant `scripts/evidence/k138/p_probe_mutant.py` (no probe of a foreign-group parent shard) | the live test exits 1 (REMOVED) for unlink and rmdir |
| `tests/test_k138_replay.py` (replay selector), 3 runs | pass; the old "no foreign-group read" assertion is now "probes in either group, UNREGISTERED is a miss, FENCED is returned" |
| `test_namespace_session` (`foreign_group_receipt`), 3 runs | pass |
| K138 live test (unlink-first and rmdir-first) | pass, 8 of 8, 0 EIO |
| `scripts/tests_for.py meta/meta_apply` (49) and `server/raft_host` (210) | 259 of 259 pass |
| `make -i test` | rc 0, no failure |
| TSan / ASan `tests/sanitizer_check.sh` | PASS (70 run, 0 failed) / PASS (84 run, 0 failed) |
| K138 unit, replay and live test under TSan and ASan (scratch copy of the gate script, not committed) | PASS 3 of 3 each |

Not run under a sanitizer: the K154 live test (the fault client `tests/faults/symlink-replay-client` is not a sanitizer build).

### Review round (Nov 22): transaction first copy, content check, wiring

Tree: the branch at the commit that adds the txn log assertion (test-only commits plus one `EFS_FAULTS` log line in
`raft_host.c`), devel `8f2ac6540` plus the client hook, the test and the same log line. node9900, logs `k154i-*.log`.

| Check | Result |
|---|---|
| `tests/test_k154_foreign_retry.py cross unlink`, `cross unlink txn` (3 runs each), `cross rmdir` (2) on the branch | all SURVIVED: the re-created file keeps its inode and the content `second` (asserted), exit 0, 3 to 6 s each |
| same-group controls (unlink, rmdir, unlink txn) | SURVIVED |
| `tests/test_k154_prepared_retry.py unlink` and `rmdir` (3 runs each, node9900, commit of this page's follow-up; logs `k154j-*`) | all PASS, 4 to 7 s: BUSY while PREPAREd, the call returns 0 with the recorded answer after COMMIT; the rmdir case splits the directory and removes an odd-lane child (transaction path) |
| mutant, one command: `python3 scripts/evidence/k138/p_probe_mutant.py [LOG]` on a build host (copies the tree, mutates, builds, runs `cross unlink`, deletes the copy; log `k154j-p-probe-mutant.log`) | KILLED (exit 0; 1 = survived, 2 = build/setup failure) |
| same three on devel | cross unlink 2 of 2, cross unlink txn 2 of 2, cross rmdir 1 of 1: REMOVED, exit 1 |
| mutant `scripts/evidence/k138/p_probe_mutant.py` (a script; it edits a disposable copy, the daemon is rebuilt, then the live test runs) | cross unlink, cross unlink txn and cross rmdir: REMOVED, exit 1: killed |
| `test_namespace_session` (now with the collected-window and `txn_first_copy_receipt` cases) and `test_k138_replay`, 3 runs | pass |
| K138 live test, unlink-first and rmdir-first | pass |
| `python3 tests/test_make_test_recipe.py` with three new `test-long` lines and budget rows (15 s, 2 slots) | PASS, budgeted gate 1584 s of 1750 s |

The product code is unchanged since the first K154 gates (TSan, ASan, `make test`, `tests_for` in the section below);
those were not rerun.

### Fenced session and collected receipts (requirement 1)

`efs_session_fence_local` (`src/meta/session.c`, about line 430) deletes the fenced epoch's op-id window on that shard
itself, in the same apply that raises the rejection floor; there is no separate later collector for the window. So
"collected" means: receipt gone, floor `reject_below` raised. `efs_meta_apply_opid_probe` calls `efs_session_accept`
first, so a request with the old epoch answers `EFS_ERR_FENCED`, never "no receipt". `foreign_group_receipt` asserts the
receipt is stored, runs `fence_local` on P, asserts the window key is NOT_FOUND, and then asserts the probe answers FENCED;
it finishes the fence (ack on both shards) and asserts FENCED again. The gate returns it as an error
(`host_remove_replay` maps only UNREGISTERED to a miss), so a retry of a fenced session is refused and never treated as a
first attempt. A shard the session never registered is not visited by the fence ("its window stays until it is"); the
retry is admitted on H, where the session registers at the current epoch, and a globally fenced session cannot register.

### A first copy that is still uncommitted (requirement 2)

Single-entry first copy: all three writes are entries of group A's log (the split, since the parent row lives in group A,
the first copy, its receipt), so they are totally ordered. Ordered before the split it has applied, with its receipt on
P, before the gate can read the split layout (a ReadIndex on A): the probe of P hits. Ordered after the split it applies
with the layout SPLITTING, and the own-group check (`efs_meta_apply_name_in_group` in `apply_unlink_cmd`, the same guard in
`efs_meta_apply_rmdir_group_admitted`) finds the name's dentry shard in group B and answers BUSY without touching it.

**Transaction first copy (`host_unlink_txn`; the rmdir transaction in `server_raft_host_rmdir`): not a hole.** The review
supposed the receipt is folded on P only at COMMIT. It is not: PREPARE already writes it.
1. `host_unlink_txn` PREPAREs, for every participant, `host_dent_drop_prep` (an exact-value DEL intent on the P dentry
   key) and `host_prep_opid(h, dsh, ...)` (`raft_host.c`, the loop after `fill_txid`; in the rmdir transaction the same
   calls at about lines 22605 and 22628). `host_prep_opid` calls `host_prep_raw(..., EFS_TXN_REDUCE_OPID, ...)`: a
   PENDING reduction record on the window key of `dsh`. In a LOCAL directory `dsh` is P.
2. The gate reads P through `host_opid_replay` (`raft_host.c`, at about 18684): a raw probe miss is followed by
   `efs_txn_opid_replay` on the same window key (`src/meta/txn.c`, `opid_pending_cb`, about 834 to 893). A pending record
   for this seq is answered BUSY unless the coordinator's fresh decision is COMMIT, in which case it is a hit with the
   recorded reply. BUSY stops the retry before any lookup. After RESOLVE the window itself holds the receipt (hit).
   `host_remove_replay` now calls `host_opid_replay` on P in either group, so this check runs for P as well.
3. A first copy that PREPAREs only after the retry has passed the gate is stopped by its own intent: the exact-value
   intent on the P dentry (`host_dent_drop_prep` passes the dentry value captured under the old layout) cannot match once
   the retry removed the name and another client re-created it under the new layout, and the retry's and the first copy's
   transactions that both want the same dentry meet an EXCL intent (BUSY) instead of both committing. The split itself
   does not refuse the prepared drop (the parent update is a commutative delta), but it does not need to: the migration of
   that one name returns BUSY while an intent stays on its source key: the cross-group migration is a transaction
   (`host_dir_migrate_txn`, PREPARE at `raft_host.c:21152`), and its PREPARE meets the pending intent at `txn.c:511`
   (`same_txid` mismatch, `EFS_ERR_BUSY`). The same-group single-KV migration (`dir_layout.c:224`) is not this case.

Tests: `txn_first_copy_receipt` in `tests/test_namespace_session.c` PREPAREs an op-id receipt on P with the real
`efs_txn_prepare_opid`: the plain probe misses (the case the review feared), `efs_txn_opid_replay` answers BUSY while the
coordinator is undecided, a hit once it is COMMIT, and the window holds it after RESOLVE. Live: `test_k154_foreign_retry.py
cross unlink txn` forces the first copy down the transaction path (`EFS_FAULT_UNLINK_TXN_FILE`; the test asserts the
server logged it), loses its reply, splits, re-creates the name and resends: devel removes the new file, the branch and
the mutant behave as in the single-entry case (see Results). Live, the pending first copy: `test_k154_prepared_retry.py [unlink|rmdir]` holds the first copy
between PREPARE and COMMIT (`EFS_FAULT_REMOVE_HOLD_PREPARED_FILE`; unlink forced onto the transaction path, rmdir of a
scattered child, which takes it by itself), cuts the client's reply wait to 1 s (`EFS_FAULT_REMOVE_RECV_MS`; the server's transaction recovery aborts an undecided PREPARE after about 6 s, so the natural 30 s resend would find it gone: the first attempt at this test, with the 30 s wait, did exactly that and the retry ran the unlink afresh), waits for the resend to reach `host_remove_replay` (barrier: the
stderr line `host-fault: remove replay BUSY`), releases the first copy and checks that the call returns 0 with a recorded
answer (`opid-receipt: replay`) after the BUSY. Not covered live: a retry that overtakes a first copy between its gate and
its PREPARE (argued in 3, no test).

### Cost (requirement 4)

`scripts/evidence/k138/remove_cost.py 300 [even|odd]`, 4 alternating pairs (pair 1 devel first, pair 2 branch first,
...), p50 / p90 per run in µs, devel `8f2ac6540` against the branch:

| Names | devel p50 / p90 per pair | branch p50 / p90 per pair | medians devel -> branch |
|---|---|---|---|
| even lane (dentry in the parent's group; unchanged path) | 647/698, 676/724, 660/696, 670/703 | 696/732, 631/697, 697/746, 665/716 | p50 665 -> 680.5, p90 700.5 -> 724 |
| odd lane (dentry in the other group; the new probe) | 1767/1912, 1899/2078, 1858/1993, 1708/1842 | 1908/2032, 1872/2028, 1866/2042, 1973/2097 | p50 1812.5 -> 1890, p90 1952.5 -> 2037 |

Both differences are within noise. The same-group (even) path does not execute the new probe; its median p50 moved
+15.5 µs with pair differences +49, -45, +37, -5. The cross-group path reads one more local key; its median p50 moved
+77.5 µs (+4.3 %) with pair differences +141, -27, +8, +265 µs, a spread larger than the difference: four pairs do not
show a cost of that size, and more pairs have not been run. The host was shared (load about 30 of 192 cores).
