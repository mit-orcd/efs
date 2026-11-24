# K150: receipt floor and window collection: plan (Nov 24)

**Verdict: NOTRUN (plan only, step 1 of R2). No product code changed. Read for review by the coordinator before step 2.**
This page changes no K row, ledger line, checklist item or status README.

- Purpose: build the fix [K150](../k/K150.md) owes (user, Nov 24: "Build the fix"). Design origin: section 4 of the [measurement page](k150-receipt-windows-20261121.md); the windows belong to [K114](../k/K114.md).
- Source read: devel `f6704c81d` (wave 121 ledger), branch `claude/r2-k150-receipt-floor-12ae4b`. Method: `graphify explain` on `efs_session_fence_local`, `efs_meta_apply_opid_probe`, `efs_session_accept`, then the call sites below; nothing was built or run.
- Nothing here was run on a host. Every claim is "by reading, devel `f6704c81d`" unless marked otherwise.

## 0. Findings that change the page-21 design

1. **Most readers already funnel through one function.** `opid_probe` and `opid_item` in `src/meta/meta_apply/init.c` both call `efs_session_accept` first and then `opid_get` (the window `efs_kv_get`). Roughly 30 call sites (create, namespace, xattr, attr, readdir, append, lock, hold, host probes) go through them. One edit in `opid_get`/`opid_probe`/`opid_item` covers them; the old page's list of line numbers is mostly unnecessary. Only the readers that read window bytes **themselves** need their own edit (section 2).
2. **The floor on the local row inherits the transaction interlock for free, and also its cost.** `efs_txn_prepare_opid` (txn.c:1022) and the append, REPORT, mtime and hashed-create paths guard or exclusively image the *same* local row (`efs_session_prepare_namespace`, `efs_session_prepare_owner`, `session_owner_capture`). `store_local` already returns BUSY under such a guard or intent. So a collect that writes the local row **skips automatically** while any transaction of that session is in flight on that shard. The price: a transaction that captured the old row image before the collect fails its PREPARE with STALE and retries (the same mechanism a fence uses). Section 5 bounds this and tests it.
3. **The LEASE_EDGE window already has its own `floor`** (`edge_window.floor`, `src/meta/session.c:1020-1100`). A seq at or below it answers `EFS_ERR_STALE`, not the OPID stub. A collected edge window needs the same answer from the shard floor. Collecting it also has to retire the closed-lease tombstone rows the edge code retires today (the `retired[]` loop in `lease_guarded_edge`), which the old page did not mention.
4. **Two seq spaces, not one.** OPID and LEASE_EDGE ops share the mount's op-id space (`opid_begin`/`opid_try_begin`, `src/client/inode_rpc.c:403`, `2710`); blocking WAITs have their own (`wait_next`, `wait_inflight`, `opid_refresh_wait_ack`, `2625-2669`). The floor row carries two numbers.
5. **Local rows are never deleted.** No code deletes `EFS_KV_KIND_SESS_LOCAL` (callers of `efs_kv_key_sess_local`: `session.c` 99, 120, 209, 499, 535; `append_plan.c` 25; `raft_host.c` 18861, 22139; none deletes). The local row (31 B plus overhead) therefore stays per session per touched shard after any fence. After this fix it is the **only** per-shard residue. K150's invariant becomes "windows are bounded by live work; one local row per touched shard remains" and the row should say so. Whether to collect local rows after a completed barrier is a separate decision (it is the durable rejection floor for `efs_session_local_revoked`, used by `put_ticket.c:733` and `put_orphan.c:121`).
6. **A sibling leak not covered by K150's numbers:** `EFS_KV_KIND_APPEND_RECEIPT` and `EFS_KV_KIND_TRUNCATE_RECEIPT` are per-inode windows (key = inode/uuid/epoch, 31 B) with the same fold/probe code; nothing in `fence_local`/`finish_fence` deletes them. They are **not** in scope and not measured here (section 8); they are not a reader the floor must cover (they are never collected, so they never lose a watermark).

## 1. The design re-derived against today's code

### 1.1 What is stored and where

`struct efs_sess_local` (`include/efs/session.h:41`) and `load_local`/`store_local` (`session.c:92-132`) hold the 8-byte row `established(4) | reject_below(4)` under key `(shard, KIND_SESS_LOCAL, uuid)`; the key has **no epoch**, the row carries the epoch. Windows are keyed `(shard, kind, uuid, epoch)` for kinds `OPID` 6, `WAIT_WINDOW` 58, `LEASE_EDGE` 32 (`kv_key.c:164-188`, `session.c:1045`).

New row, same key, 24 bytes:

```
established(4) | reject_below(4) | floor_op(8) | floor_wait(8)
```

- `EFS_SESS_LOCAL_VAL` 8 → 24 (`include/efs/session.h:19`). Every exact-image user takes the size from the macro (`append_plan.c` 22-29, 75, 143, 406, 458, 1176; `raft_host.c` 18860, 22034, 22189 `gp[4+...]`); tests that hard-code 8 are listed in section 7.
- `floor_op` = the highest op-id seq acknowledged by the client **for epoch `established`**, collected here: every OPID and LEASE_EDGE receipt at or below it is gone and a seq at or below it is already acknowledged. `floor_wait` likewise for the WAIT window.
- **Epoch binding:** the row has one `established`; the floors belong to it. `efs_session_establish` and `efs_session_register_establish` keep both floors when `epoch == loc.established` (a retry must not lose them: that would re-open every collected seq) and write 0 when establishing a higher epoch. `efs_session_fence_local` sets both floors to 0 together with `reject_below` (after that `accept` returns FENCED before any floor is read, so the reset is belt and braces).
- **Old rows (fail closed, no compatibility):** `load_local` today accepts `vlen >= 8` and ignores extra bytes. It becomes `vlen != 24 → EFS_ERR_PROTO`. An 8-byte row from an old build makes every request on that shard fail with PROTO until the cluster is formatted fresh. "Absent floor = 0" would be provably safe for an *old row read by a new binary*, but it would let an old binary silently ignore a new floor on downgrade, which the no-compatibility rule says to refuse; there is no store format version in `include/efs` or `src` (searched Nov 24), so strict length is the only gate. This is the one on-disk change; it needs a freshly formatted cluster.
- The raft log gains one command (section 4); old logs are not read (fail closed: unknown sub-command is `EFS_ERR_UNSUPPORTED`, already the default case of `apply_session_cmd`).

### 1.2 One helper for every reader: the overlay

The window already has the floor's semantics in its own field: `highest_contiguous_seq` plus `efs_opid_ack()` (`src/sim/opid.c:204`: advance the watermark, shift the bitmap, drop cached replies at or below). A collected window is exactly "a window whose watermark is the floor and whose cache and bitmap are empty". So the floor is applied to a window by **acking it with the floor**:

```c
/* new, session.c: read window `kind` for (shard,uuid,epoch); absent or older than the floor
 * => the window as it would be after an ack of the floor. */
int efs_session_window_get(kv, shard, uuid, epoch, kind, out, &len);          /* reads kv */
int efs_session_window_overlay(kv, shard, uuid, epoch, kind, cur, cn, out, &on); /* bytes already read (txn view) */
```

Downstream code is unchanged: `efs_opid_probe` on overlaid bytes answers the existing "acked and reclaimed" stub (`seq, rc=EFS_OK, ino=0, extra=0`) for seq ≤ floor, and `efs_opid_fold` on overlaid bytes keeps writing windows whose watermark is ≥ floor. Invariant (checked by `meta_apply/check.c`): **a stored window has watermark ≥ floor**, because every writer folds from overlaid bytes. The floor row is read only when the window is absent or its watermark is below the floor (the accept in `opid_probe` already loaded the local row: it returns the floors, no second get on the hot path).

Exact-image transactions are the one place the overlay must not touch: `expected` stays the **raw stored bytes** (or ABSENT), only the new value is folded from overlaid bytes (section 2, reader R6).

### 1.3 Collect primitive (`session.c`, apply level)

`int efs_session_collect(kv, shard, uuid, epoch, ack_op, ack_wait, uint32_t *state)`; per shard, in this order:

1. `load_local`. Skip with `state=STALE` unless `established == epoch && epoch >= reject_below`. (A collect for a fenced or replaced epoch changes nothing.)
2. Candidate floors `f_op = max(floor_op, ack_op)`, `f_wait = max(floor_wait, ack_wait)`. Never above the ack carried by the command.
3. For each space, load its windows (OPID and LEASE_EDGE for the op space, WAIT for the wait space). A space is **collectable** only when, after acking the window with `f`, the OPID/WAIT window has `ncache == 0 && bitmap == 0` and the LEASE_EDGE window has every reply at or below `f` (its closed-lease tombstones, `!old.flags && old.seq == reply.seq`, are deleted in the same batch by the loop already in `lease_guarded_edge`, factored into one helper). Any receipt above `f` leaves that space untouched, floor included (**skip**, not BUSY).
4. For each window to delete: `efs_txn_key_exclusive` on its key and a pending-reduce check on its prefix (the scan `opid_pending` in `txn.c:866` already does with a seq; the collect needs the "any record" form). A hit skips the space.
5. `store_local` for the raised floors goes in the **same** `efs_kv_batch` as the window deletes (today `store_local` does its own put; the collect builds the local-row item itself after the same `efs_txn_key_exclusive`/`efs_txn_key_guarded` checks `store_local` runs). A guard or intent on the local row (any in-flight transaction of this session on this shard) skips the shard.
6. Nothing is written when no window exists and the floors would not rise (the common idle case is read-only).

`state` per shard is OK (collected or already clean) or SKIPPED; the command reply carries the skipped mask (section 4). The result is deterministic in log order and idempotent (floors are maxed, deletes of absent keys are OK), so a replayed entry after restart or snapshot install changes nothing.

## 2. Every reader of a window, and its answer at or below the floor

**How the list was made complete.** (a) Graph: `graphify explain efs_meta_apply_opid_probe` (30 edges) and `efs_session_accept` (64); (b) key kind: every use of `efs_kv_key_opid`, `efs_kv_key_wait_window`, `EFS_KV_KIND_OPID`, `EFS_KV_KIND_WAIT_WINDOW`, `EFS_KV_KIND_LEASE_EDGE` under `src/` and `include/` (`grep`, every hit, including the two places that rewrite `key[2]` of an OPID key to another kind: `session.c:331,444,451`); (c) function: every caller of `efs_opid_probe`, `efs_opid_fold`, `efs_opid_window_unpack/pack`, `edge_window_load`, `efs_meta_apply_opid_probe[_wait]`, `opid_item`. Each hit is classed below; `src/sim/` (the model, and `src/sim/opid.c` which holds the shared fold/probe implementation) was read and has no separate reader. **Step 2 adds a guard test (section 7.2) so a later reader that bypasses the floor fails the build; that is the only protection against a miss after today.**

| # | Reader (file, function) | Reads | Today | At or below the floor |
|---|---|---|---|---|
| R1 | `meta_apply/init.c` `opid_get` ← `opid_probe` (`efs_meta_apply_opid_probe`, `_wait`) and `opid_item` | OPID, WAIT | accept, kv_get, `efs_opid_probe`/`efs_opid_fold` | accept returns the floors; `opid_get` returns overlaid bytes. Probe: hit with the reclaimed stub (rc OK, ino 0), never applied. `opid_item`: seq ≤ floor is a protocol violation (the probe answered earlier in the same serialized apply) and returns `EFS_ERR_STALE` before any effect (fail closed). **Callers, unchanged:** `create.c` 150/176/325/568/710; `namespace.c` 65/458/502/1071/1097; `xattr.c` 155/246; `attr.c` 372/450; `readdir.c` 691; `append.c` 597/698; `append_plan.c` 121; `lock.c` 211; `session.c` 699; `raft_host.c` 17905, 18163, 18194, 18451, 19064, 19082 (`host_opid_replay`) |
| R2 | `raft_host.c` `host_lock_receipt_proof` (~18262) | OPID or WAIT, reads the key itself after ReadIndex, "independently of admission" | absent window → 0 ("not recorded") | switch to `efs_session_window_get`: absent window with floor ≥ seq → stub, so a lock request acked and collected is not re-queued or re-proposed. It reads the floor by key, not through `accept` (it ignores admission by design) |
| R3 | `raft_host.c` `host_utimens` replay read (~23930; `efs_txn_read` of the OPID key, then `efs_opid_probe`) | OPID through txn visibility | `NOT_FOUND` → treated as not recorded | `efs_session_window_overlay` on the bytes the txn read returned (`NOT_FOUND` → overlay of empty), so an absent window with a floor answers the stub |
| R4 | `session.c` `efs_lease_hold_apply` (749) | OPID key, own `kv_get` and fold | probe at 699 via R1, then raw window read and fold | read through `efs_session_window_get` so the fold starts from the overlaid window (records stay ≥ floor); the probe at 699 already answers ≤ floor |
| R5 | `lock.c` `lock_complete` (222) | OPID or WAIT, own `kv_get` and fold | raw read and fold | `efs_session_window_get` before the fold; probe at 211 via R1 |
| R6 | `append_plan.c` UTIMENS owner capture (121-134) | OPID, exact-image transaction | probe via R1; raw `kv_get` into `c.receipt.expected`; `efs_opid_fold` into `value` | `expected` = raw stored bytes (the image check compares stored bytes); `value` = fold of the **overlaid** bytes. Seq ≤ floor never gets here (probe hit) |
| R7 | `txn.c` OPID REDUCE resolve fold (2097-2113, `res_add_put`); `decode_opid` 807; prepare 1022; `opid_pending` 866 | OPID reduction records | fold into `cur` as stored | a collect cannot run while a reduce record exists on that window (step 4 above, and the reduce's PREPARE guards the local row through `efs_session_prepare_namespace`). Defence in depth: the resolve fold uses the overlay (needs the kv in `struct res_acc`: verify in step 2) and a record whose seq ≤ floor aborts the resolve with an error (fail closed) |
| R8 | `session.c` `lease_guarded_edge` (1171) and `lease_guarded_probe` (1315) | LEASE_EDGE | `seq <= window.floor` → `EFS_ERR_STALE` | `seq <= max(window.floor, floor_op)` → `EFS_ERR_STALE`, same answer as today, from the floor already loaded by `accept` |
| R9 | `meta_apply/check.c` (invariant check, 40-60 area) | window bytes | validates uuid and epoch | add: stored OPID or WAIT window ⇒ watermark ≥ floor of its local row (the invariant of 1.2) |
| D1 | `session.c` `efs_session_fence_local` (434-451), `finish_fence` (323-331), `efs_lease_guarded_retire` (1282) | delete windows | unchanged | not readers: deletes. `fence_local` also zeroes the floors |

**Not windows of this change (never collected, no floor):** `EFS_KV_KIND_APPEND_RECEIPT`/`TRUNCATE_RECEIPT` windows (`meta_apply/append.c` 272, 337, 393, 436, 683, 851, 926; `append_plan.c` 713, 1130-1154; `check.c` 50). They go through the same `efs_opid_probe`/`efs_opid_fold`, which is why the guard test must key on the **key builders and kinds**, not on `efs_opid_probe`. They are listed in the guard test's allowlist as "not collected", with the reason.

## 3. Replay and safety argument

The collect is one **log entry** applied in log order on every member, with the window deletes and the floor raise in one `efs_kv_batch` per shard. Everything below follows from that plus "a seq at or below the floor is answered from the floor before any window is consulted".

| Case | What is in the log / who applies what | Why safe |
|---|---|---|
| **Retransmit before any collect** | seq s twice, both before the COLLECT entry | Unchanged: the window (or the floor-overlaid window) answers the second from the receipt |
| **Retransmit after the collect, the client has acked s** | COLLECT(ack ≥ s) at index c, request s at index r > c (a delayed forward, a second leader's proposal) | The probe overlays the floor: s ≤ floor → stub, no effect. Without the floor the absent window would load empty and apply s a second time. This is exactly the K150 hazard and the reason the floor ships with the collect |
| **Acked and replayed after a reconnect** | the client never resends an acked seq (`opid_end` releases the slot only after the final return); a packet from an earlier attempt can still arrive | Same as the previous row; the epoch is the session's, a reconnect keeps it (a new mount is a new uuid) |
| **Leader change between ack and collect** | the fan-out RPC is retried at the new leader; the old leader's proposal may or may not have committed | Idempotent and monotone: floors are `max`, deletes of absent keys succeed. A new leader probes only after ReadIndex (`host_read_index` before `host_opid_replay`, `host_lock_receipt_proof`, R3), so it sees either the window or (window gone and floor up) from the same atomic batch, never a gap |
| **Collect applied on a member while a replayed request is in the log behind it** | members apply the same entries in the same order; the request at r > c meets the floor on every member; one at r < c meets the window | Deterministic: the verdict depends on log position only. A lagging follower converges to the same state |
| **Leader probe before propose (`host_opid_replay`) vs collect in the same window** | probe at ReadIndex i < c sees the window → replay hit or new; the entry it then proposes lands after c | The entry, if the probe said "new", applies at r > c and re-checks in apply: floor overlay answers the stub only for s ≤ floor, and s ≤ floor means the client already acked s. A "new" verdict for an s the client has not acked is never at or below the floor (the floor rises only to the client's own ack, below) |
| **Snapshot install** | the snapshot is the KV state at one index: local row (floors) and window rows consistent as of that index | Atomic batch means no snapshot has the windows gone with the floor still low |
| **Restart with a floor** | the KV is durable; entries after the applied index are re-applied | COLLECT re-applied: no change. Requests re-applied meet the floor or the window as before |
| **Next epoch after a fence** | FENCE_LOC raises `reject_below` and zeroes the floors; the next epoch's requests meet `accept`: `established == epoch` required; windows are keyed by epoch | An old-epoch request is FENCED before any floor read. A new epoch starts at floor 0 (establish of a higher epoch writes 0; same-epoch re-establish keeps the floor) |
| **COLLECT of epoch E arrives after establish(E+1) or after FENCE_LOC(E)** | the command carries E | Step 1 skips unless `established == E && E >= reject_below`; E's ack can never raise E+1's floor |
| **Fence while a collect is in flight** | COLLECT before FENCE_LOC: floors raised, then the fence deletes the windows of the fenced epoch (already gone) and zeroes the floors. COLLECT after: skipped | Both orders end in the same state: no windows, `reject_below` raised |
| **No unacknowledged operation is answered as done** | the floor is `max(floor, ack)` with the client's contiguous ack, and a space is raised only when every receipt in it is ≤ that ack | A completed-but-unacked receipt (seq > ack) blocks the collect of its space. An op that never applied and was given up by the client is already "acked" by the contiguous-ack contract (the slot is released), and today's window watermark already answers it as done; the floor does not widen that |
| **A buggy client acks too high** | the ack is client-supplied, as every ack folded into a window is today | Only that client's own later seqs are affected (answered as done without effect); no other session's state is touched. Apply rejects `ack == UINT64_MAX`. Not a new trust assumption |
| **Collect under a transaction** | PREPARE guards or EXCL-images the local row (`efs_session_prepare_namespace`, `efs_session_prepare_owner`, `session_owner_capture`) and the window key | The collect skips (never BUSY): `efs_txn_key_exclusive`/`efs_txn_key_guarded` on the local row and on each window key, and the reduce check. A transaction whose captured local-row image predates a collect fails PREPARE with STALE and retries (the K132 fence rule). Bounded in section 5 |

## 4. The fan-out

**Command.** `EFS_MD_SESS_COLLECT` (sub 21, next free after `EFS_MD_SESS_HOLD` 20; `include/efs/meta_cmd.h:244`), modelled on `FENCE_LOC` (`[tag, sub, uuid:16, epoch:4, word:4, mask:8]`): add `ack_op:8, ack_wait:8` → exact length 50, one command per (bitmap word, Raft group), so at most 32 shards per command (a word's 64 shards split by parity across the two groups, as in `efs_session_revoke`). Apply = `efs_session_collect` for each mask bit, reply `apply_extra` = the skipped mask (clean or collected shards leave their bit 0). Fixed-length, bounded, no variable list.

**Who proposes.** The client, through the same `struct efs_session_rpc` submit the revoke uses (`session_revoke_submit`, `inode_rpc.c`), so the server side is the existing session RPC path to the group's leader. `efs_session_busy_retry_ok` (`include/efs/session_revoke.h:40`) and the RPC payload allowlist get the new sub; the fan-out loop itself lives in a **new file** (`src/common/session_collect.c`, a sibling of `session_revoke.c`) so that W8's file is not edited beyond the allowlist line.

**What the client sends.** It already knows the shard of every op-id request it sends (it routes by shard: `rpc_send_recv_shard_once`). One bit per shard in a client-global 512-byte "dirty" bitmap is set at send (one line at the op-id send path and the WAIT and lease-edge paths; exact sites found in step 2). The ack is read under `opid_mu` the way `opid_refresh_ack` and `opid_refresh_wait_ack` compute it (lowest in-flight seq minus 1).

**When (no new timer).** One call in the existing 100 ms lease-retry worker `efs_open_retry_worker` (`src/client/efs_fuse/open.c:1026`), next to `append_publish_idle()`, which is an idle step of the same kind. The step does nothing unless **all** hold: dirty bitmap non-empty; the contiguous op ack and the wait ack are both at their maximum (nothing in flight, so every receipt on every dirty shard is at or below the ack); and the ack is higher than at the last attempt. Then it sends one COLLECT per non-empty (word, group) unit on the revoke's parallel stage machinery, clears the bits of shards the reply does not list as skipped, and stays dirty for the rest.
- **Cost:** a quiet session costs one atomic read per pass. A burst that touched D dirty shards costs at most `ceil(D/32)`-ish units (worst 128 units for 4096 shards, each ≤ 32 shards) per **idle edge**, not per pass; one Raft entry per unit; apply work per shard is ≤ 5 point reads and one batch.
- **Bound:** no unbounded command (32 shards, fixed length), no polling loop (the attempt gate is "ack advanced", an event, not elapsed time), no new thread or timer.
- **A shard whose group has no leader:** the submit fails after its normal redirect/retry; those bits stay dirty and are retried only on the next ack advance or at unmount (the revoke deletes the windows anyway). A client that stays idle while the group recovers keeps those windows until its next op-id completes or it unmounts: that is the stated residue of "no polling".
- **Busy sessions:** a session that is never idle never collects (bounded by the shards it touched, as today). A count-triggered variant (collect when ≥ 64 dirty shards even with ops in flight) is possible but adds proposals under load; recommended **not** in step 2 (decision for the coordinator, section 9).
- **Unmount:** unchanged. `efs_client_session_end` fences, which deletes the windows and zeroes the floors.

## 5. The interference cost of the local row, and the fallback

The collect rewrites the row append, REPORT, mtime and hashed-create transactions use as an exact image/guard. A transaction of the **same session** that captured the row, then meets a collect before its PREPARE, gets STALE and retries. Why this is small: the fan-out runs only on an idle edge (no op in flight) from the worker thread that also runs `append_publish_idle()`, and each shard is collected at most once per ack advance. Step 2 measures it (K129-style: a writer at idle edges, count retries and REPORT/append BUSY per collect, compare with the build without the call) and keeps the test as a gate. **Fallback if it costs a retry rate:** move the floors to their own row `(shard, KIND_OPID_FLOOR, uuid, epoch)` of 17 bytes (epoch-keyed, so fence and establish need no reset and the local row stays 8 bytes). It costs one extra row per touched shard (about 40 B) and a new kind number; the readers, the overlay and the collect are unchanged. The coordinator asked for the local row; this is the one deviation I would trigger on evidence.

## 6. Interaction with changes since the page was written

| Area | State on devel `f6704c81d` | Effect on this plan |
|---|---|---|
| K161 (BUSY for unresolved intents), wave 117 | merged; `efs_lease_hold_apply` reads its row intent-aware (`efs_meta_apply_get_parent_row`) | My edit in that function is the window read at 749, away from the row read. No overlap |
| K163/K168 (W8: fences, hints), wave 121 | merged on devel; `session_revoke.c` and `efs_mgmt` fence owned by W8 | I touch only the one-line allowlist in `include/efs/session_revoke.h` and add a new file. If W8 still has edits there, I rebase the one line. No edit to `host_hint_*` |
| K165 (R1: rename txn), **not on devel** | owns `server_raft_host_rename_at`, `host_ug_capture`, the REPORT wait, `efs_meta_apply_decide_guarded`, a shared ino fold in `txn.c` | The rename's op-id probes reach windows through R1 (`namespace.c` 65/458/502, `opid_probe` in `init.c`); I change `opid_get`/`opid_probe`/`opid_item`, **not** those call sites. In `txn.c` I touch only the OPID REDUCE resolve (R7, `res_add_put` at 2097-2113), not the shared ino fold. If R1 lands first my diff rebases on it; if it moves the OPID resolve I stop and ask |
| K129 (W6: dead append owners, operator fence only) | closed; no session expiry in alpha | The append owner image is the main local-row interference case (section 5). No code overlap |
| K138 (X3, `efs_meta_apply_opid_probe`), K114 U4 | merged | `init.c` has no other live owner I know of; coordinator to confirm |

**My edit sites, by file:** `src/meta/session.c` (new collect, overlay, load/store/establish/fence_local, edge floor, hold read), `src/meta/meta_apply/init.c` (`opid_get`/probe/item), `src/meta/meta_apply/check.c`, `src/meta/lock.c` (one read), `src/meta/append_plan.c` (R6 only), `src/meta/txn.c` (R7 only), `src/server/raft_host.c` (three places: `host_lock_receipt_proof`, the `host_utimens` read, one `case` in `apply_session_cmd`), `include/efs/session.h`, `include/efs/meta_cmd.h`, `include/efs/session_revoke.h` (one line), new `src/common/session_collect.c`, `src/client/inode_rpc.c` (the dirty bit at the send path, and an exported `efs_client_receipt_collect_step`), `src/client/efs_fuse/open.c` (one call). The shared-file edits are call-site-sized. I will not touch the functions the rules list for other sessions.

## 7. Tests

### 7.1 What step 2 writes (each fails on devel, passes on the branch)

1. **Growth → bound** (`tests/test_session.c`, `test_k150_window_growth` turned into a bound): same shape (8 shards touched by a live and a dead session, a lock-only shard, an edge shard). After the acks and one collect per shard: OPID/WAIT/EDGE rows = 0 for the live session, local rows still 8+1+1, 24 B each; the never-collected dead session keeps its rows until fenced. Byte table before and after.
2. **Replay per reader class** (one test per row of section 2; the apply-level ones in `tests/test_session.c`, `test_meta_apply.c`, `test_lock.c`, `test_txn.c`, the host-level ones in a `test_k150_host_replay` through the real host as `test_k114_read_sites.py` does): R1 (create, mkdir, unlink, rename, link, setattr, xattr, readdir-verdict, hold), R2 (flock request acked and collected, then proposed again: refused as acked, not re-queued), R3 (utimens), R4, R5, R6 (exact image with a floor), R7 (reduction for a seq at or below the floor), R8 (edge replay at or below the floor). Each does: apply s, ack, collect, replay s through the reader → stub or STALE, the effect and the counters unchanged.
3. **Collect rules:** receipt above the ack skips; a guard on the local row skips; an EXCL on a window key skips; a pending reduce skips; wrong epoch skips; fenced epoch skips; same-epoch re-establish keeps the floors; higher-epoch establish zeroes them; idempotent re-apply; snapshot-style copy of the KV after the batch is consistent.
4. **Old row:** an 8-byte local row is refused with `EFS_ERR_PROTO` (fail-closed test).
5. **Command codec:** exact length, reserved bytes, the skipped mask reply, `efs_session_busy_retry_ok`.
6. **Live:** a mount that creates files across many shards, then idles: row count of OPID, WAIT, EDGE per session before and after (the idle step, no unmount); the same mount killed (SIGKILL) while busy and fenced with `efs-mgmt raft-session fence`: rows gone, local rows remain. Plus the K129-style interference measurement of section 5. Gate and budget rows go in `tests/budgets.tsv` (new rows only).
7. TSan and ASan for the new client step (`opid_mu` order, the dirty bitmap) and `make test`.

### 7.2 Guard test: a new reader cannot bypass the floor

`tests/test_k150_reader_guard.py` (host Python 3.9, compiled with `py_compile`): parse every `.c` under `src/` into functions by brace matching, find those that mention `efs_kv_key_opid(`, `efs_kv_key_wait_window(`, `EFS_KV_KIND_OPID`, `EFS_KV_KIND_WAIT_WINDOW` or `EFS_KV_KIND_LEASE_EDGE` (or assign `[2] = EFS_KV_KIND_...`), and compare with the committed table `tests/k150_window_sites.tsv` (file, function, class). A function not in the table fails ("new window access: say how it meets the floor"). Class `FLOOR` must contain `efs_session_window_get`, `efs_session_window_overlay`, `efs_session_accept_floor` or a call to `efs_meta_apply_opid_probe[_wait]`/`opid_item`; class `DELETE` and `NOT_COLLECTED` (append/truncate receipts) carry a one-line reason. Mutant: remove the helper call from one `FLOOR` row and the test fails; add a new reader and it fails.

### 7.3 Mutants (each killed by a named test above)

1. floor not consulted in one reader (one mutant per row R1..R8);
2. floor raised past the ack (`max(floor, ack+1)`, or the floor taken from the window watermark instead of the ack);
3. collect under a guard/EXCL/pending reduce (the skip removed);
4. collect with a receipt above the ack (the "every receipt ≤ ack" check removed);
5. epoch check removed (E's ack raises E+1's floor);
6. same-epoch re-establish resets the floors;
7. `fence_local` leaves the floors;
8. floor and window delete in two batches (a gap).

## 8. Scope: what stays as it is

- **Operator-free fencing of dead sessions** (the page's point 6) is **not needed** for the invariant K150 states, "bounded by live work", **for a session that is alive**: after step 2 its windows are collected at every idle edge. It does not close a session that **dies unclean**: a dead client sends no more acks, so windows left since its last idle edge stay until an operator fences it. The user ruled "operator only, no session expiry in alpha" for K129 (Nov 21); I keep to it. The residue for a dead session is bounded by the shards it touched since its last idle collect, at most 4096 × 1951 B (the old worst case), typically a handful of receipts. What then remains to publish: "a session that dies unclean keeps the windows of the shards touched since its last idle edge until `efs-mgmt raft-session fence`; every touched shard keeps one 24-byte local row for good".
- The local-row collection after a completed barrier (finding 5), the APPEND/TRUNCATE_RECEIPT windows (finding 6), a count-triggered fan-out for never-idle sessions, and any server-side expiry are separate pieces.
- The sim model (`src/sim`) keeps its own in-memory window and is not changed, unless a test there compares local-row bytes (checked in step 2).

## 9. Questions for the coordinator

1. **Floor on the local row (recommended, the user's design) or on its own 17-byte row?** I recommend the local row and the section 5 measurement as the gate; the own-row variant is the fallback on evidence.
2. **Idle-only fan-out** (recommended) or also a count trigger for busy sessions?
3. Is `include/efs/session_revoke.h` free for the one-line allowlist edit, and has R1 a date for landing? I will rebase on it before step 2 touches `txn.c` and `init.c`.

## 10. Not verified

(Sections 11 to 13 were added in review round 1; same limits.) Nothing in this plan was built or run. By reading only: the claim that the apply, probe and txn paths behave as described on every transport (host-level paths are read at the cited lines, not exercised); that `struct res_acc` has the kv for the R7 overlay; the exact client send sites for the dirty bit; that no other deleter of `KIND_SESS_LOCAL` exists outside `src/` (tools, scripts); the number of rows and bytes a real mount leaves (only the Nov 21 apply-level numbers exist); the interference rate of section 5.

## 11. What the client acknowledges, and whether "at or below the floor" can cover a seq never executed (design review, Nov 24)

By reading `src/client/inode_rpc.c` (devel `f6704c81d`); nothing run.

**11.1 Scope of the ack: global per session and seq space, not per shard.**
- One identity per mount: random uuid, `opid_epoch = 1`, one `opid_next` counter, one in-flight table `opid_inflight[EFS_OPID_INFLIGHT]` (16 slots) (`opid_seed_locked` 292-310; `client_internal.h:127-141`). A second table `wait_inflight` and counter `wait_next` is the blocking-WAIT space (`inode_rpc.c:2625-2650`). PUT ids and publication ids are other spaces and use no window.
- The ack is **the lowest in-flight seq minus 1**, taken under `opid_mu`: at admission `q->ack = (low ? low : seq) - 1` (`opid_take_locked`, 396); refreshed before each send and retry by `opid_refresh_ack` (581-595, `opid_retry_ack` 597) and, for WAIT, `opid_refresh_wait_ack` (607-621). Admission refuses a new seq 16 or more above the oldest in-flight one (371), so the span is at most 16.
- It reaches a shard only inside the 36-byte op-id suffix of a request (`opid_suffix` 571 → `efs_opid_req_pack`). The server folds it into a window only when that request records a receipt (`efs_opid_fold`, `src/sim/opid.c:283`, calls `efs_opid_ack`); a probe never advances it; the edge window folds it into `floor` (`lease_guarded_edge`, `session.c:1196`). **No request carries the ack to a shard that the request does not name.** So today each shard's watermark is the highest ack among the recording requests *it* saw, and a shard never visited again keeps its old windows: that is K150.
- The contract is documented and already tolerates "never served here": `include/efs/opid.h:11-16` ("the watermark advances past seqs it never served"), `efs_opid_ack` (`opid.c:204-232`).

**11.2 Because the ack is contiguous, it cannot pass a seq that is still in flight.** A seq stays in its slot from admission until `opid_end` (471-492); while it is there every ack is below it, so a delayed *first send of an op the client is still waiting on* is never at or below any ack. The question is only about seqs whose slot was released without a verdict.

**11.3 Seqs released without a reply (the cases the review asks about).** `opid_end` runs after the transport call **whatever its result** on these paths, so the next ack passes the seq although the client never had a reply and the op may have been applied, may still be queued, or never reached the server:
- MKDIR/CREATE dual path 1750; UNLINK/RMDIR 3443; SETATTR 3557 (after the NET/NO_QUORUM/BUSY retry loop 3544-3556 gives up); HOLD 3759; FLOCK 3860; LINK 3904; XATTR set/remove 4530.
- Careful paths keep the slot until a verdict or a revocation: the create request (`create_request_rpc` 1876 ends only when `reply.known`; 1891 only when the session is revoked; cancel 1927 only if never attempted) and the lease edge (2753, `known == 1`).
- Revocation ends a slot too (1891, 2760): the epoch is dead, the floor is irrelevant.

**11.4 Answer.** Yes: "at or below the floor" can cover a seq never executed on that shard, executed with the reply lost, or still in a leader's forward queue or in the network after the client gave up. This is the existing contract of the window watermark (11.1), not something the floor adds. What the floor changes:
1. **Determinism.** Today a late copy of an abandoned seq applies if its shard's window never saw an ack past it and is dropped if it did, depending on which requests happened to visit that shard. After a collect on that shard it is always dropped. The set of late applies only shrinks.
2. **The answer a late copy gets.** Today's window answer for a seq at or below the watermark is the stub `rc = EFS_OK, ino = 0`. A server-side waiter can mistake that for a grant: `host_lock_wait` (`raft_host.c` ~18163, 18194) and `host_lock_receipt_proof` finish a WAIT with the stored rc when the probe hits ("only a committed stored result proves completion"); a WAIT the client abandoned (slot ended after a cancel or give-up) with the floor above it would answer OK for a lock never granted. Nobody is listening (the client ended the slot), but an OK for a non-event is the wrong answer. **Revision proposed to the table in section 2:** the floor is an explicit check, `seq <= floor → EFS_ERR_STALE` with ino 0 (the edge window already answers STALE at its floor), done in the readers before any window read, and the overlay is dropped (the fold stays as it is, an absent window folds from empty because `seq > floor` is the only seq a fold ever sees). In-window stubs for seqs at or below a live window's watermark stay as today. This also saves the window `kv_get` on the floor path. Callers must treat STALE with no effect: `lock_wait_finish` already has `w->fenced → EFS_ERR_STALE`; to be proven per reader class by the section 7 replay tests.
3. **No case where a seq the client still waits for is covered** (11.2), and the collect carries only an ack computed the same way (`efs_client_receipt_collect_step` reads `(low ? low : next) - 1` under `opid_mu`; a seq taken after that read is above it).

**11.5 Unknown-outcome ops and a logical retry.** A client that gave up on seq s and retries the same logical operation takes a new seq s'. If s's late copy applies, both can take effect: possible today when the shard has not seen an ack past s, impossible after a collect with this change. The floor never makes that worse.

## 12. Receipts on more than one shard

Searched today: every `opid_item` call (`attr.c:450`, `append.c:698`, `namespace.c` 65/458/1097, `create.c` 23/176/325/710, `readdir.c:691`, `xattr.c:246`), every `host_prep_opid` call (`raft_host.c` 22223, 22533, 23141, 23473, 24953, 25642, 25657), `lock_complete`, `efs_lease_hold_apply`, `lease_guarded_edge`.

| Operation | Receipts and where | One logical op, how many shards hold its receipt |
|---|---|---|
| CREATE, MKDIR, UNLINK, RMDIR, LINK, RENAME_AT, including every cross-group two-phase form | one OPID record on **one** shard: the dentry shard `dsh` (the REDUCE of `host_prep_opid(h, dsh, …)` and `opid_item(..., dsh/admitted, …)`); in `server_raft_host_rename_at` the two `host_prep_opid` calls (25642, 25657) are exclusive branches (`dsh == ssh` or `sh == dsh && dsh != ssh`). Other participants (parent inode, child inode, source dentry shards) carry prepared images and decisions, **no OPID row** | 1 |
| SETATTR/UTIMENS/XATTR, HOLD, append reserve | one window on the inode (or session) shard; HOLD also writes a `CLOSE_STEP` obligation on the anchor shard keyed by the same identity (`session.c:739`), which is an obligation consumed by the close processor, not a receipt | 1 |
| Lock (FLOCK non-wait) | OPID window on the inode shard; WAIT submit/grant/cancel: WAIT window on the inode shard, own seq space | 1 |
| Lease edge | LEASE_EDGE window on the inode shard; the create's pending token is kept in the **lease row** (`q->id.seq <= lease.token → STALE`), not in a window | 1 (the edge) plus a lease row that is not collected |
| K138 remove retry (`efs_meta_apply_remove_probe`, `namespace.c:490-511`) | one receipt, recorded on the shard the gate admitted; a retry probes up to three candidate shards because a split can move the dentry shard | 1, probed on up to 3 |

**Can one participant collect while another still needs the receipt?** For a two-phase op, only `dsh` holds a receipt, so no other participant needs one; a retry is answered by `dsh`'s window or, after a collect, its floor. Details:
1. **Pending reduction.** The REDUCE_OPID record sits on `dsh` from PREPARE until RESOLVE, and `efs_txn_prepare_opid` (`txn.c:1022-1030`) guards `dsh`'s local row (`efs_session_prepare_namespace`). The collect skips under that guard and under any reduce record on the window key (section 1.3 steps 4-5), so `dsh` cannot collect an op whose receipt is not yet materialised, and a collect on another participant does not touch `dsh`.
2. **Per-shard floors are independent, which is safe.** A shard collects only seqs at or below the client's ack, which holds for the whole session; a seq at or below it needs no answer from anyone.
3. **A retry landing on a shard other than the one holding the receipt** (a split moves the dentry shard between attempts) is missed today for CREATE/MKDIR/LINK/RENAME (`host_opid_replay` probes one shard) and is covered for removes by the three-candidate probe. The floor changes neither: the probe set stays the same, and on each probed shard the floor answers where the window answered (STALE instead of the receipt). The one new consequence: a candidate shard that collected answers STALE at the first probe where today it would answer the receipt; the remove probe returns on any non-zero (`if (rc) return rc`), so the verdict is "acknowledged, no effect", which is correct for a seq the client has acked and not the original rc. Test: a remove acked, collected on `admitted`, split moves `dsh`, the late retry arrives: no second remove.
4. **Gap to prove in step 2, not assumed:** whether any path writes the same identity's OPID record on two shards in one command. Reading found none; the guard test of section 7.2 keeps it that way by also flagging a function that calls `opid_item` or `host_prep_opid` twice on different shard arguments.
5. **WAIT and OPID windows of the same lock request** live on the same inode shard and have separate floors (`floor_wait`, `floor_op`), so collecting one cannot hide the other.

## 13. Added questions

4. Floor answer: explicit `STALE` check before any window read (recommended, section 11.4) instead of the overlay stub?

## 14. Review round 2 (Nov 24): decisions that replace earlier text

Where this section and sections 1 to 13 disagree, this section wins. Review result: PROCEED WITH CHANGES; the floor in the local row and the idle-only fan-out are approved.

**14.1 The floor rule, one meaning everywhere (B1, replaces the overlay and the R7 abort).**
- `covered(kind, seq)` = `floor_epoch == request epoch && seq <= floor_{op|wait}`. No overlay of window bytes.
- **Probes** answer `EFS_ERR_STALE`, ino 0 for a covered seq (section 11.4), before any window read. In-window stubs stay as today.
- **Every fold that would record a receipt drops the put when its seq is covered** (the existing "unrecorded, never unapplied" rule of `opid_item` returning 0, `lock_complete`, `efs_lease_hold_apply`, the append_plan UTIMENS capture, and the REDUCE resolve at `txn.c:2097-2113`, which returns 0 for the record). It never aborts. Reachable case: the client gives up on a rename and releases the slot (`inode_rpc.c:3492`, setattr 3556), goes idle, COLLECT raises the floor past s, and the two-phase transaction still PREPAREs and resolves its receipt: the op applies, its receipt is dropped, a later copy of s answers STALE. `host_prep_opid` and `efs_txn_prepare_opid` do **not** check the floor (a PREPARE of a covered seq is allowed; only the resolve drops it); both are classed `PREPARE` in `tests/k150_window_sites.tsv` (section 7.2) with that reason.
- R7 in the table of section 2 is replaced by this. Test: late PREPARE and late RESOLVE after a collect (new, section 14.6).

**14.2 One serializer and a format that cannot leave a floor unset (B2).**
- Row (28 bytes, `EFS_SESS_LOCAL_VAL` 28): `established(4) | reject_below(4) | floor_epoch(4) | floor_op(8) | floor_wait(8)`. Any other length is `EFS_ERR_PROTO` (fail closed).
- `local_pack()` and `local_unpack()` in `session.c` are the only code that builds or reads the row. Writers that today fill it by hand are converted: `efs_session_register_establish` (206, 216-217), `efs_session_prepare_owner` (533-546; added to the edit list: it now takes the **stored bytes** as both image and value, the row is rewritten with its own bytes, never re-serialized), `store_local`, `efs_session_establish`, `efs_session_fence_local`. The other readers of the image keep taking the size from the macro (`append_plan.c` 22-29, 75, 143, 406, 458, 1176; `raft_host.c` 18860, 22034, 22189).
- **Epoch binding in the row (C6):** the floors apply only when `floor_epoch` equals the request's epoch. Establish and fence need no reset logic: establish of a higher epoch leaves the old `floor_epoch`, which no longer matches; the collect writes `floor_epoch = epoch` and starts the floors from 0 when it differs. Same-epoch re-establish keeps them by construction.
- Tests: every writer is run and the stored row is compared with `local_pack(local_unpack(row))` and its floors with the expected values; a source test (`tests/test_k150_reader_guard.py`) fails when `efs_store_be32` fills a buffer of `EFS_SESS_LOCAL_VAL` outside `local_pack`.

**14.3 Collect details (C1).** When a collect deletes a window its new floor is `max(f, window watermark, edge window floor)`, so a late COLLECT(f) with f below an in-band ack cannot lower coverage. Floors never decrease (floor_epoch equal) and never exceed the command's ack except through this max.

**14.4 Fan-out (C2, C3, C4, C5).**
- **C2, two gates.** Op space is collected when no op-space slot is in flight; WAIT space when no wait slot is in flight. A unit carries `ack_op` and `ack_wait`; a closed gate sends 0 for its space (a no-op there). **Residue:** while a flock WAIT is blocked, WAIT windows on its shard stay (the wait's own receipt is above the ack); the op space collects regardless.
- **C3, the receipt shard, not the routed shard.** The server picks the dentry shard (`raft_host.c:20614`, `host_prep_opid(h, dsh, …)`); a rename is routed to the owner of `old_parent` (`inode_rpc.c:3488`). For non-directory ops (SETATTR, XATTR, HOLD, FLOCK, WAIT, lease edge) the receipt shard is the routed inode shard. For the six directory ops the reply carries it: one new field `receipt_shard` (uint16, 0xFFFF = none) in `struct efs_msg_inode_reply` (`include/efs/protocol.h:1330`, fresh-build protocol, no fallback), set by one helper at the places where the receipt shard is fixed (`host_prep_opid` callers and the `opid_item` shard arguments), and the client sets its dirty bit from it, not from the route. If a reply lacks it the client marks the routed shard (conservative for LOCAL layout). **Risk, stated:** the helper call sits in `raft_host.c` handlers R1 is changing; step 2 adds it last, as the smallest possible hunk, and falls back to "directory ops dirty the routed shard and the shards of the touched set found by one GET sweep at unmount" if the merge with K165 makes the hunk unsafe.
- **C4, skipped shards.** A shard whose reply bit says SKIPPED stays dirty and is retried only when its space's ack next advances. The common skip is a lazily resolved reduce right after a two-phase op; its residue is one idle edge. The live run counts skipped units per collected shard.
- **C5, no race, no stall.** Each dirty bit carries a generation: the sender copies the bitmap and the generation before sending and clears a bit only if its generation is unchanged and the reply says clean. The step runs in `efs_open_retry_worker` (`open.c:1016-1025`) **but never sends there**: it only signals a small collector thread started by `efs_open_retry_start` (stopped with it), so a group with no leader stalls the collector, not the K159 pin expiry or `append_publish_idle` in the same pass. The collector's RPCs use the revoke's stage machinery with the same per-submit deadline as the revoke's steps; it is the only caller, one unit sequence at a time; at unmount it is stopped before `efs_client_session_end` (the fence deletes the windows).
- **Non-FUSE clients (`efs-bench`, tools):** they never run the open-retry worker, so they never collect during the run; their windows are bounded by touched shards. Every client that shuts down cleanly goes through `efs_client_session_end` (`node_cache.c:1200`, the common shutdown), which fences and deletes them; a bench killed with SIGKILL is the dead-session case of section 8.

**14.5 Answers to the points the reviewer did not check.**
- `append_plan.c:1031`: the `efs_opid_fold` over `receipt->expected` is the APPEND receipt of an atomic append (`images[2]`, key kind `EFS_KV_KIND_APPEND_RECEIPT`, verified at `meta_apply/append.c:926`). Per-inode window, never collected, not in scope; class `NOT_COLLECTED` in the guard table.
- REPORT and publication transactions run **without a slot**: their ids come from `efs_client_publication_id(sequence, …)` and `efs_client_put_id` (`inode_rpc.c:313, 323`), own counters, and they write PUBLICATION, PUBLICATION_FLOOR, PUT_FLOOR and PUT_TICKET keys, none of the three window kinds (key-kind search of section 2). They interact with the floor only through the local row guard (the owner image), the section 5 race.
- Non-FUSE clients: above.

**14.6 Added tests.** (1) late PREPARE and late RESOLVE after a collect: the op applies, the receipt is dropped, a repeat answers STALE; (2) a hand-serialized row with unset floors is refused by `load` and caught by the writer test; (3) a late COLLECT(f) after in-band acks does not lower coverage; (4) epoch E+1 seq 1 after a high floor at epoch E is not covered; (5) the dirty-bit race (a bit set during a send survives the send's reply). Mutants added: a fold that aborts at or below the floor instead of dropping; a writer that writes 8 bytes; floor_epoch not compared; max with watermark removed; bit cleared by an older generation.

**14.7 Step 2 order.** Serializer and format (with the refusal of other lengths), then the readers with their replay tests, then the collect, then the fan-out; measure rows and bytes per session and shard before and after; `make test`, TSan, ASan; the page. `txn.c` and `raft_host.c` edits stay inside the op-id prepare and resolve functions and the probe call sites; I expect to merge devel when K165 lands.
