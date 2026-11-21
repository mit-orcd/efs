# K150: receipt windows per touched inode shard: measurement and design (Nov 21)

**Verdict: NOTRUN for a fix (coordinator's ruling: stop at measurement and design). PASS for the characterisation test.**
This page changes no K row, ledger line, checklist item or status README. No product code changed.

- Purpose: [K150](../k/K150.md), found by the U4 review (N1, [page](k114-u4-finish-20261119.md)).
- Source: branch `claude/x4-k150-receipt-windows-a1f6ef` from devel `5a0ecccca`; the only change is `tests/test_session.c` (`test_k150_window_growth`, a case in the existing `./tests/test_session` row of `tests/budgets.tsv`).
- Environment: fstor007 (`/tmp/efs-x4-k150`, `make -j16 all efsd` with an own `EFS_FUSE_PREFIX`), in-memory KV, apply level, no Raft, no network.
- Reproduce: build `tests/test_session`, run `./tests/test_session test_k150_window_growth`. Raw log: `~/efs-artifacts/x4-k150-20261121/` (`run.log`, `SHA256SUMS`).

## 1. Measured growth (per session, per touched inode shard)

| window | key | rows per shard | one receipt | full window (16 receipts) |
|---|---|---|---|---|
| OPID (`EFS_KV_KIND_OPID`) | 23 B | 1 | 69 B | 489 B |
| WAIT (`EFS_KV_KIND_WAIT_WINDOW`) | 23 B | 1 | 69 B | 489 B |
| LEASE_EDGE | 23 B | 1 | 73 B | 973 B |

The test touches 8 shards for a live session and a second session that is never fenced, plus one lock-only shard and one lease-edge shard: rows grow by one OPID and one WAIT row per shard touched (8 → 16 OPID rows for two sessions, 9 WAIT rows). After every op-id was acknowledged (`ack` above every seq) the row count is unchanged: acked windows are never collected. A 17th receipt is refused (`EFS_ERR_NOMEM`, the op applies unrecorded), so a window never exceeds 489 B.

## 2. Hard upper bound

`EFS_SESSION_BITS` is 4096: a session can touch at most 4096 shards. Worst case per session: 4096 × (489 + 489 + 973 + 3 × 23) ≈ 8.3 MB and 12,288 rows. For 1,000 sessions that never get fenced: ≈ 8.3 GB and 12.3 M rows, if every session filled every window on every shard. The realistic case (one receipt each, a session that touched 765 shards as in A11) is 765 × (69 + 69 + 69) ≈ 160 KB, 2,300 rows; for 1,000 such sessions ≈ 160 MB across the cluster's groups. The bound is large only for sessions that are never fenced (next point); it is not a small number, so it is a leak for dead sessions, not a published limit.

## 3. When rows go away today

- The revoke fence (`efs_session_revoke`, `src/common/session_revoke.c:300` onward: BEGIN, FENCE_LOC + ACK per touched shard, FINISH) deletes the OPID, WAIT and LEASE_EDGE windows of the fenced epoch on every touched shard (`efs_session_fence_local`, `src/meta/session.c:406`).
- **A clean unmount does fence** (this corrects the premise of the scope question): `efs_client_session_end` (`src/client/inode_rpc.c:4560`) calls `efs_session_revoke` after the last settle, always (D42). Its rows are collected at unmount, unless that revoke fails (it then stays resumable with `efs-mgmt raft-session fence`).
- Rows stay for good for a mount that **dies without unmounting** (SIGKILL, power loss, host loss) until an operator fences it: nothing in `src` revokes a dead session by itself (`efs_session_revoke` has exactly two callers, the client unmount and `efs_mgmt`). The test shows this: the never-fenced session keeps its N OPID rows after the live one is fenced.
- Measured by test, not by a live mount: mount/touch/unmount at the apply level is BEGIN + per-shard FENCE_LOC/ACK + FINISH (the test), and the live unmount path was read, not run. A live mount-and-unmount count (`efs-mgmt` row scan) was not done.

## Open question: do fences reach shards where a session only locked?

Yes, by reading and by test. A window can only be written after `efs_session_accept` passes, which needs the shard's local row; every production path that establishes it registers the shard first (`efs_session_register_establish` sets the touched bit and the local row in one batch; `ESTABLISH` runs only after a durable REGISTER: `host_mkdir_admission_apply`, `raft_host.c:1683-1690`). The revoke fences every touched bit, so a shard touched only by a lock (the test's lock-only shard has only a WAIT window) loses it at the fence.

## 4. Design (not implemented)

1. **Ack floor on the per-shard local row** (`struct efs_sess_local`): a new `floor` field, bound to the epoch, raised only to the client's acknowledged contiguous seq (never to merely completed seqs), reset on establish and fence.
2. **Collect primitive** in `session.c`: delete a shard's OPID, WAIT and LEASE_EDGE windows and raise the floor in one batch, only when every receipt in them is at or below the ack; skip, never BUSY, under an exclusive or guarded transaction intent (`store_local` and the window key can be frozen by an exact-image transaction).
3. **Fan-out command**: the shard learns the ack only inside the next op-id request on that shard, and that request records its own receipt, so fold-time collection never reaches zero rows. An idle shard needs a session command carrying the ack to the touched shards, proposed from `raft_host.c` / `session_revoke.c`.
4. **Readers that must consult the floor** (one `session.c` call each): `opid_probe` and `opid_item` in `src/meta/meta_apply/init.c`; `src/meta/txn.c` (807, 873, 1022, 2097); `src/meta/lock.c` (211-224); `src/meta/append_plan.c:121`; `meta_apply/{append,attr,xattr,readdir}.c`; `raft_host.c` 17909, 18649, 20080, 23323; the edge-window probe in `session.c`.
5. **Replay argument.** An absent window loads as an empty one (`window_load`, `cn == 0`, watermark 0), so a replayed seq that was acked and collected would look new and apply a second time. With the floor, a seq at or below it is answered as already acknowledged (the existing reclaimed-stub reply, `rc` OK), never applied; a seq above it takes the normal path. The floor holds only acked seqs, and a request on the next epoch is not compared with it (it is epoch-bound), so a fresh op is never answered as acked.
6. **What could ship alone:** nothing needs shipping for clean unmount (it already fences). The one independent piece is operator-free fencing of dead sessions (session liveness expiry calling `efs_session_revoke`), which closes the leak of point 3. The floor, collect primitive and fan-out go together.

## Remaining

K150's invariant (receipt state bounded by live work) is not met for live sessions and for sessions that die uncleanly. Owners that must agree before any code: W4 (`lock.c`), X3 (`init.c`, `raft_host.c` remove paths), W1/W7/Y3 (`raft_host.c`), W6 (`append*.c`). For the row: "OPEN, measured: ≤ 8.3 MB per session worst case, clean unmount collects, unclean death leaks until an operator fences; the fix is a design decision (floor + fan-out); the dead-session fence is the independent part."
