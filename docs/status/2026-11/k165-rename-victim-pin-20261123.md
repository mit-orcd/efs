# K165 design: pin the replaced file in the first PREPARE round (Nov 23 2026)

Purpose: Task R1 step 1 for [K165](../k/K165.md) (rename over a file that is written in a loop retries about six times). A design
note by reading; no product change, no run. Verdict: DESIGN, safe by the argument below; NOTRUN (nothing measured by me).
Source read: `98791e1b8` (wave 118, branch `claude/r1-k165-rename-pin-ca8287`), `src/server/raft_host.c`, `src/meta/meta_apply/pins.c`,
`rows.c`, `src/meta/txn.c`, `src/meta/session.c`, `src/client/ops.c`. Numbers marked "X5" are from
[the K159 page](k159-rename-open-time-20261123.md); all other numbers are counts from the code.

## Answer in one paragraph

Pinning is safe and I recommend it. The rename already captures the victim's rows (`host_ug_capture`), but it places the first
intent on them only in the last PREPARE round (`host_ug_pin`, lanes of the other group) or in the middle of the PREPARE loop
(`k_nino`, a version-keyed EXCL that an unversioned truncate does not move), and it compares everything again at the decision.
The change: one batch of exact-value intents on the victim's inode row and on **all** its active lanes, proposed first, one wait;
the rest of the transaction is unchanged, and the DECIDE_GUARD compare stays exactly as it is (it remains the authority for late
copies). Once the pin has applied, a truncate, publication, append, open, unlink or second rename of that file meets an intent and is
refused with BUSY instead of invalidating the rename. What is left of the window is the one round between the capture and the pin
(about 0.3 ms by X5's 2.5 ms for the whole loop, a prediction, not a measurement), and a refused pin ends the attempt after about
two rounds instead of about ten.

## 1. The current shape

All lines are `src/server/raft_host.c` unless named.

Capture and checks (`server_raft_host_rename_at`, starts at 24927):

1. ReadIndex of the groups, source dentry and inode, victim dentry (`ndent`), `nrow = efs_meta_apply_get_inode(ndent.ino)` after the
   ReadIndex of the victim's group (K149, 25207).
2. `host_ug_capture(&ug, &nrow, ...)` (25237, defined 22653): only for a regular victim with `nlink == 1`. It reads the lanes
   (`host_read_inode_lanes_reuse`), then `efs_meta_capture_lane_pins` (`pins.c:19`): the inode row image and digest, for every
   active lane of the **inode's own group** `own_mask`/`own_seq` (a compare, no image), and for every active lane of the **other
   group** a pin image (`im->key`, expected == value) plus its shard in `parts`.
3. `host_victim_check` (25242, 22584): the K126 compare of the caller's tuple (ino, generation, nlink; revision and size for one link).
4. Namespace images (`dst_before`, K166's `two_dseq`, 25421), `xput` (25340: a lease holder keeps an nlink 0 row), parts (25447).
5. `EFS_FAULT_RENAME_HOLD_CAPTURED_FILE` hold (25512); `rename guard attempt begin` is logged just before it (25508).

PREPARE and decision (all after the hold):

| step | line | key and kind | rounds |
|---|---|---|---|
| `host_ug_txid` | 25526 | the txid is searched until its coordinator is the inode shard | 0 |
| loop over `parts` | 25533 | per part, each `host_prep`/`host_prep_*` is `host_propose_wait`: propose and wait, one Raft round each, sequential | one per call |
| src dentry drop, dest dentry PUT (exact image `dst_before`), dseq bumps, lane stamps, op-id window, parent deltas, moved inode delta | 25533-25590 | EXCL_VALUE / REDUCE_* | 5 to 8 |
| victim inode row | 25599-25604 | `!xput`: `EXCL` with the **version** `nver`, DEL (`k_nino`); `xput`: `REDUCE_INO` nlink-- (commutative) | 1 |
| victim reap marker | 25606-25623 | `EXCL` on the anchor shard, `!xdir && !xput` | 1 |
| `host_ug_pin` | 25632 (22709) | one `TXN_BATCH` of `EXCL_VALUE` for the other group's lanes, one wait | 1 (0 if no such lane) |
| DECIDE_GUARD | 25641 | `host_txn_commit_ex` with the guard: at apply `efs_meta_apply_decide_guarded` (`pins.c:201`) compares the row digest and the own-group lane seqs with the capture; mismatch decides ABORT and answers STALE | 1 |
| RESOLVE | 20268 | one batch for all parts | 1 |

By my count a same-directory rename over a one-lane victim is 7 to 10 sequential PREPARE rounds (5 to 8 for the dentries, parents and moved inode, one for the victim row, one for the reap marker), one DECIDE and one RESOLVE. X5 wrote "about
three Raft rounds (2.5 ms)" for the window; I did not trace the round count, so what I rely on is X5's measured 2.5 ms and the order of the calls above
(the round count is the first thing step 2 traces).

What a concurrent operation does today (by reading; "moved" = row digest or lane seq differs at the decision):

| operation | before the victim's PREPARE applied | after it |
|---|---|---|
| TRUNCATE (`host_truncate_lazy`, 23961; apply `append.c:380`) | applies, moves the inode row (epoch, base size): the version sidecar of `k_nino` does **not** move (unversioned apply), so the PREPARE still succeeds and the decision is STALE. This is the whole K165 trace (5,510 STALE) | `meta_write_check` (`rows.c:37`) finds the EXCL intent on the inode row: BUSY, the truncate retries with `usleep(1000 << attempt)`, 16 tries |
| WRITE publication (REPORT) | writes lane rows: own-group lane `seq` moves, STALE at decision; other-group lane: pin PREPARE refuses a moved value (STALE) | only the other group's lanes are protected, and only from `host_ug_pin` on; an own-group lane is never protected, only compared |
| APPEND (reserve, receipt, cursor) | moves size/lane: the K126 size compare or the decision refuses | `rows.c:46-58`: an intent on the inode row freezes the append keys: BUSY |
| OPEN (lease edge) | succeeds, its edge writes the inode row's neighbourhood: a later decision STALE | `lease_open_guard` (`session.c:606`) BUSY, K159's `host_lease_intent_wait` (15442) waits for the RESOLVE. With `xput` there is no EXCL, so an OPEN is **not** blocked |
| UNLINK of the victim name | its own guard (`host_unlink_txn`); the loser fails on the dentry image | the dentry intent and `k_nino` conflict: BUSY for the later one |
| second RENAME over the same victim | exact dentry image (`dst_before`) refuses the later (STALE or BUSY) | same |

## 2. The proposed shape

When `ug.on` (a regular victim with one link, the case `host_ug_capture` already selects):

1. **Pin batch, first, one wait.** Immediately after the `rename guard attempt begin` hold, before the PREPARE loop, one
   `TXN_BATCH` (the `host_mtime_prepare` path of `host_ug_pin`, 21317) with an `EXCL_VALUE` intent on:
   - the victim's inode row, expected = the captured image (`ug.plan->cmp.row`): op DEL when `!xput`, op PUT of the image folded
     with nlink - 1 and the ctime when `xput` (the same fold the `REDUCE_INO` resolve applies; step 2 reuses that function and a test
     compares both byte for byte). This **replaces** the `k_nino` PREPARE of 25599-25604 (one key, one intent per transaction);
   - every active lane, own group **and** other group (today only the other group). `efs_meta_capture_lane_pins` gets the own-group
     image too; the own-group lane shards join `parts` (lane 0 is the inode shard, so a one-lane file adds no participant).
2. If any intent is refused the attempt ends at once: `STALE` for a moved value (free retry on the client, `ops.c:1820`),
   `BUSY` for another transaction's intent (see §5), after a DROP of the pinned shards only (today `host_drop_parts` drops every part, one round each).
3. The PREPARE loop, `host_ug_txid`, the reap marker, the guards (`gv`, `xdseq`) and the DECIDE_GUARD with its compare are unchanged
   and keep their order. The compare is **kept**: it is what refuses a late copy once the pin is gone (§3, §4).
4. `xdir`, `nlink > 1`, no victim, a non-regular victim: `ug.on` is 0, nothing changes, no pin (K164/K166 paths untouched).

Why this removes the retries: a truncate or write that arrives after the pin has applied is refused at its own apply, so the rename's
state cannot move any more; one that applied before is caught by the pin's exact-value PREPARE (STALE) one round after the capture instead of
at the decision ten rounds after it. The window is the capture-to-pin round, not capture-to-decision.

## 3. How long the pin is held and what ends it

Held from the pin batch's apply to the RESOLVE, about one round less than the whole transaction plus the DECIDE and RESOLVE, a few ms. Ends on every path:

| path | what ends it |
|---|---|
| commit | RESOLVE COMMIT after the DECIDE_GUARD (20268) |
| any later PREPARE refused | `host_drop_parts` (25634): DECIDE ABORT and RESOLVE |
| DECIDE_GUARD STALE | the entry itself decided ABORT, `host_fin_add(... HOST_FIN_ABORT)` (20253) resolves |
| DECIDE BUSY (wait ran out) | the finisher decides ABORT after `HOST_FIN_DECIDE_NS` (1 s) |
| coordinator death after the pin | K148's dead-issuer recovery (`host_recover_dead_issuers`, 25806: issuer silent one election timeout, `HOST_DEAD_AGE_NS`, 0.5 s, driven by any writer that meets the BUSY on the shard) or the age scan at `HOST_REC_AGE_NS` (5 s) |
| the leader of the pin's group changes | the intents are in the log; the same recoveries find them |

No operation waits forever: the writers listed in §1 do not wait on the pin, they get BUSY and retry on their own bounded ladders
(truncate 16 tries; REPORT's BUSY pause; the client). The two that wait on an intent are bounded: the OPEN's `host_lease_intent_wait`
and the LOOKUP wait end after one read grant (`HOST_READ_TRIES x HOST_TICK_US`, 400 ms). A pin therefore costs a writer one BUSY ladder step of at most
the rename's duration unless a coordinator died, and then at most 0.5 s to 5 s.

## 4. The invariants and the mechanism that keeps each

| invariant | mechanism after the change |
|---|---|
| K121: a request whose caller was told it failed never applies later over acknowledged writes | unchanged: the DECIDE_GUARD compare (row digest, own lane seqs) and the other-group lane pins stay as they are. A late copy's pin PREPARE refuses a moved value (STALE); a late DECIDE copy after the pins were aborted finds the decision row (ABORT stays) or, if retired, the compare refuses it (`efs_meta_apply_decide_guarded`, `pins.c:213-226`). The pin only makes a writer BUSY while it stands, so no acknowledged write can slip between a pin and its decision |
| K126: late duplicate refused; the victim compare | `host_victim_check` runs where it runs now (after the capture, before anything is proposed); the tuple is the caller's, the pin stores the capture it compared against. `tests/test_k126_victim.py`, `test_k126_rename_guard.py` hold a copy after the capture and after the PREPAREs; both stay valid because the hooks are before and after the pin, not inside it (step 2 adds a hook between the pin and the first PREPARE) |
| K131/K159: an open under a rename sees old or new | unchanged mechanism: the intent on the inode row blocks OPEN (`lease_open_guard`) and K159's wait ends at the RESOLVE. New: with `xput` the row now carries an EXCL (today a reduce), so an OPEN of a leased victim is also blocked for the rename's few ms, which is what the `!xput` case already does. The LOOKUP wait (replaced-name BUSY) is on the dentry, untouched |
| K164/K166: what rmdir guards | the dentry, dseq and `two_dseq`/`xdseq` PREPAREs and their order are untouched; the pin applies only to a regular last-link victim, never to a directory, so no rmdir witness changes |
| K149: the victim row is read after its group's ReadIndex | untouched: the pin follows the capture, the capture follows the ReadIndex |

## 5. Lock order and deadlock

Every PREPARE is no-wait: a conflicting intent answers BUSY at apply and the caller aborts and goes away. Nobody waits while holding
an intent (the rename holds its pins only while it proposes the next rounds, it never waits for another transaction), so there is no
wait cycle.

- A truncate or publication that already holds its own intents on the victim's lanes (multi-chunk file: `host_truncate_lazy` pins
  the other group's lanes) when the rename's pin arrives: the rename's pin is the later arrival, BUSY, it aborts its pinned shards, the truncate finishes
  (milliseconds). The reverse order: the truncate's pin PREPARE meets the rename's intents and the truncate retries (`rc BUSY`, backoff). Who is refused: the later arrival at the key.
- Two renames over the same victim: both put the inode-row pin first, in one Raft group; the log order picks one. For a victim whose lanes are
  all in the inode's group (every file below two groups' worth of chunks, in particular the one-lane case) the whole pin is one batch in one log: the loser is refused entirely, the
  winner proceeds, no partial hold. For a victim with lanes in both groups the two batches go to two logs and can split (A wins group 0, B wins
  group 1): both abort and retry. That livelock is possible in principle, already exists for truncate against truncate and unlink against unlink (`host_ug_pin`), is bounded by the
  client's tries and deadline, and adds no sleep; I do not add a tie-break.
- A victim that is also its source's hard link: `nlink > 1` (`host_ug_capture` returns at once) or the same (ino, generation) as the source (`xist = 0`): no pin.
- A rename moving the victim (the victim is another rename's source, whose inode row carries a `REDUCE_INO`): the EXCL pin conflicts with the pending reduce, BUSY; today the same at the `k_nino` PREPARE.
- **Starvation.** The first to PREPARE wins and the other is refused once, so a writer cannot refuse the rename forever: a writer that got BUSY backs off
  (REPORT pause, truncate ladder) and the rename's pin is then in. In the other direction a pin ends in a few ms. The risk is the rename's client: a BUSY costs one of its eight tries (2 ms << t, `ops.c:1820`),
  a STALE costs none. Today a write loop gives the rename free STALE retries for 8 s; with the pin a write loop whose publications hold lane intents
  could give BUSY. **Decision for the coordinator**: (a) recommended, as in K159's `host_lease_intent_wait`: on a pin refused by another transaction's intent the handler waits for the next apply of that group
  (`host_wait_applied`, existing wait, one read grant, no new number, no sleep) and runs the attempt again, answering BUSY only when the grant ends; (b) answer BUSY as `host_ug_pin` does today, simpler and measured
  in step 2 under a write loop before anything else is added.

## 6. Cost (Raft rounds on the handler's path; by reading, untraced)

| rename | before | after |
|---|---|---|
| no victim, or a victim with nlink > 1 or a directory | P prepare rounds, 1 DECIDE, 1 RESOLVE (P = 5 to 8) | identical |
| regular victim, one lane, same or cross group, uncontended | P + 2 rounds (victim row, reap marker) , 1 DECIDE_GUARD, 1 RESOLVE; no lane pin round | 1 pin round + (P + 1) rounds, 1 DECIDE_GUARD, 1 RESOLVE: **equal** (the victim-row PREPARE moves into the pin batch; lane 0 is in the same group) |
| regular victim with lanes in the other group | as above + 1 `host_ug_pin` round | pin batch replaces both that round and the `k_nino` round: **one round fewer** |
| regular victim, many lanes (up to 64) | the other group's lanes (up to 32) are pinned, one batch | all up to 64 are pinned (one batch, one wait) and up to 63 more participants get a RESOLVE entry in the same RESOLVE batch: **more bytes per rename, the same number of rounds**. Step 2 measures a 1-lane and a 64-lane victim against devel; if the many-lane case is slower, the own-group lanes beyond lane 0 stay compare-only (the code's existing treatment) for that case |
| a failed attempt (state moved) | ~P + 2 rounds, then STALE at the decision, the finisher aborts | the pin round and one DROP of the pinned shards: about 2 rounds |

An uncontended rename does not get slower in rounds; the many-lane case is the one place it can in bytes, and is gated by a measurement.

## 7. Options rejected

- **Narrow or drop the decision compare.** A truncate is an acknowledged write; K126 (`test_k126_victim.py`) needs the compare to refuse a late copy.
- **Re-capture inside the handler** instead of failing: the caller's tuple no longer matches (K126), the client re-observes anyway.
- **Pin the inode row only** (the `k_nino` PREPARE as an exact-value image, first): fixes O_TRUNC and truncate loops, not a loop of writes (own-group lane `seq`); it is the fallback for the many-lane case, not the design.
- **Batch every PREPARE** (7 to 10 rounds to 2 or 3): cuts the window too and speeds every rename, but rewrites the PREPARE ordering and the K166 `two_dseq` logic that wave 118 just changed; not for this row. It composes with the pin.
- **A new "read and pin" PREPARE that returns the row image** (no window at all): needs a result payload on the PREPARE verdict (the apply-result ring carries 8 bytes) and a new wire kind; the one remaining round does not justify it.
- **A client-side wait or sleep** after STALE: forbidden (no sleep) and it would only move the retries.
- **GUARD_VALUE (shared guard) instead of EXCL_VALUE**: writers do not check shared guards (`efs_txn_key_guarded` is used by sessions and expiry, not by `meta_write_check`), so it would pin nothing.

## 8. What step 2 would do, and what could still break the design

- Code: `host_ug_capture`/`efs_meta_capture_lane_pins` (own-group images, an `xput` image), the pin batch before the loop in `server_raft_host_rename_at`, the victim PREPARE of 25599-25604 removed for `ug.on`, a DROP limited to pinned shards, the BUSY handling chosen in §5. The decision entry, `efs_meta_apply_decide_guarded` and the wire stay unchanged.
- Tests (fail on devel): a held truncate between capture and pin must be refused BUSY after the pin and the rename must need one attempt; guard attempts per rename with 1, 2 and 4 truncating readers (`tests/test_k131_rename_open.py`, target about 1.3); a write loop on the victim; mutants: no pin, pin released early (RESOLVE before the DECIDE), pin never released (the recovery tests of `test_k121_pin_recovery.py` style), pin on the inode row only.
- Not checked and the first things step 2 must answer: (1) the real round count and the round time (a trace); (2) that `REDUCE_INO` and the `xput` EXCL image produce the same row, including a lease holder's later close of the nlink 0 row (an EXCL on the row for those ms may BUSY the close; it retries); (3) that a publication in flight over an own-group lane does not turn the rename's STALE-free retries into BUSY (§5); (4) the 64-lane cost; (5) the K134 REPORT BUSY pause against a pinned lane (a writer stalls for the rename's ms where it did not before for own-group lanes).
- If (2) or (3) breaks, the answer is the inode-row-only variant of §7, which still fixes the truncate loop of this row.

## 9. Every writer of the victim's inode row and lanes, and what BUSY from an intent does to it (Nov 23, added for the review)

Method: every `meta_write_batch`/`meta_write_check`/direct KV writer under `src/meta` was listed with its enclosing function, then reduced to
those that can write the inode row, a lane row or a chunk row (a chunk write checks the lane's intent, `rows.c:32-47`) of a live regular file, and
each one's driver was read. "Client ladder" is `rpc_writer_retry_pause` (`inode_rpc.c:2206`): 50 ms, 100, 200, 400, 800 ms, then 800 ms, until the
call's deadline or, with no deadline, 16 attempts (`inode_rpc.c:1293`). By reading; nothing run. Rows marked (?) I did not follow to the end.

| writer (apply) | driver | what an EXCL intent on the inode row or a lane does today |
|---|---|---|
| TRUNCATE `truncate_lazy_inner` (`append.c:351`) | `host_truncate_lazy` (23961) | verdict BUSY, server loop `usleep(1000 << attempt)` up to 16 tries (about 0.7 s), then BUSY to the client, whose setattr uses the client ladder; STALE is a free client retry (`ops.c:1712`) |
| WRITE publication `publish_inner_as` (`publish.c:217`: lane, chunk, inode row) and `activate_lanes` (`lanes.c:9`) | REPORT handler, `efs_client_rpc_publication` | verdict BUSY to the client, which sleeps 50 ms << attempt, 8 attempts, then BUSY to the report loop (`inode_rpc.c:3049`). **A publication that meets a pin loses at least 50 ms.** This is the K134 pause |
| staged publication `pub_stage_*` (`EFS_TXN_PUBLISH`, `pub_stage.c:358`) | publication unit | a PREPARE: no-wait BUSY, the unit aborts and the writer retries as above |
| APPEND reserve / complete `append_reserve_inner`, `meta_append_resolve`, `append_atomic_resolve` | `host_append_*` | BUSY on the inode key freezes the append keys (`rows.c:46-58`). The client returns BUSY to the caller for INODE_APPEND with no pause (`inode_rpc.c:1283`: the unflushed-reservation barrier), the caller flushes and reports. A transaction-form completion that is refused goes to `host_append_abandon` (?) |
| SETATTR chmod/chown/mode `efs_meta_apply_setattr` | `server_raft_host_setattr` (24263) | no server retry: `host_wait_verdict` BUSY reaches the client (`namespace.c`/24372 comment, K161), client ladder |
| UTIMENS `efs_meta_apply_utimens` (`attr.c:348`) | `host_utimens`, K128 | the same mechanism as the pin: one batch of EXCL_VALUE intents on the inode row and every lane (`host_mtime_prepare`). A conflict is BUSY to the client, client ladder. **Utimens against the new pin is a symmetric pin-against-pin, no-wait, the later arrival is refused** |
| XATTR set/remove `efs_meta_apply_xattr_op` | `apply_xattr_cmd` (2118) | verdict BUSY to the client, client ladder |
| EXPIRY renew `efs_meta_apply_expiry_renew` (`namespace.c:85`) | renew RPC | `efs_txn_key_busy` on the inode key (an EXCL **or a pending reduce**): BUSY to the client, client ladder. Expiry policy and switch (`expiry.c:59-134`) check the same on their own keys |
| content fence / epoch fence `efs_meta_apply_content_fence`, `efs_meta_apply_epoch_fence` (`lanes.c:84`, `attr.c:293`) | transactions of a writer's epoch adoption | `EFS_TXN_CONTENT_FENCE` PREPARE, no-wait: BUSY aborts the writer's transaction, which its caller retries |
| LINK `efs_meta_apply_link` (`namespace.c:575`) | `server_raft_host_link` | txn with a `REDUCE_INO` on the victim: PREPARE refuses against our EXCL (and ours against its pending reduce): BUSY to the client; the K126 compare would refuse it anyway |
| UNLINK of the victim's name `unlink_batch`, `apply_orphan_unlink` | `host_unlink_txn`, `host_unlink_impl` | own guarded txn; the later EXCL is BUSY; client ladder |
| second RENAME over it, or the victim as another rename's source | `server_raft_host_rename_at` | EXCL against EXCL or against `REDUCE_INO` set_parent: BUSY; client rename ladder (2 ms << t, 8 tries, `ops.c:1820`) |
| OPEN lease edge `efs_lease_open`, `lease_guarded_edge` (`session.c:606`, `1158`) | `host_lease_intent_wait` (15442) | waits for the next apply, up to one read grant (400 ms), then BUSY; client ladder |
| lease close / release, close step `efs_close_step_apply` (`session.c:1348-1373`) | `apply_close_step_cmd` (4644), `host_gc_close_retire_batch` | checks `efs_txn_key_exclusive` on the inode key: BUSY is **not** counted as an error (`gc_reap_errors` only for other codes), the step is retried by the GC pass (?: the release RPC path not followed) |
| reclaim `efs_meta_apply_reclaim` (`reclaim.c:7`), reap `efs_meta_apply_reap_batch` | `apply_dir_cmd` (3033), `apply_session_cmd` (3227), `apply_reap_multi_cmd` (2448) | only for an nlink 0 row; after an `xput` commit the victim is one of these. Not exercised during the pin (the lease holder is the only way to reach them). BUSY: the reap marker stays, the GC retries on the wrap |
| truncate sweep `efs_meta_apply_trunc_sweep` (`tsweep.c:71`: chunk and lane rows) | GC thread, `trunc_sweep_due` (11805) | "partial/BUSY inodes retain their durable marker and return on the wrap" (11987): silent, retried next pass; a sweep is held back 2 s after the truncate anyway |
| packer `PACK_SWITCH` / `PACK_INDEX` (`pack.c`, `packer.c:1102`) | `server/packer.c` (Z4's file, read only) | the switch rewrites chunk mappings, so a pinned lane makes it BUSY; the verdict is dropped (`(void)pk_propose`, 1109), a member that did not become LIVE is cancelled (1128) and stays a candidate: silent, retried by the next scan. PACK_INDEX writes index keys, not the inode |
| recovery scans `host_txn_recover_one`, `host_recover_dead_issuers` (25806), `host_fin_one` | GC thread, REPORT path | they do not write the row, they **end** a pin: DECIDE ABORT then RESOLVE; see §3 |
| session fence, session cleanup, degraded/recovery marks (`gc.c`), locks, put tickets, query policy | n/a | they write their own keys (`session`, `lease`, `lock`, `degraded`), not the regular file's inode or lane rows; `efs_session_cleanup_apply` and lease drop reach the row only through the close step and reclaim above |
| dir layout migration `put_inode`, rmdir, mkdir, create | n/a | directories or new rows; no `ug.on` victim is a directory |

What this adds to §5 and §6: (1) only two kinds of writer pay a **sleep** for meeting the pin: a publication (50 ms << attempt) and anything on the client ladder
(setattr, xattr, utimens, link, expiry renew); the server-side truncate pays 2 ms upwards. A rename pin held for a few ms therefore costs a collided writer 50 ms or more, so step 2 must
measure the writer's throughput on the replaced file (a write loop over `f` while `g` is renamed over it) next to the rename's attempt count: the rename gets cheaper, the writer may not. (2) The packer, the sweeps and the
close step lose nothing: they retry from durable state. (3) The truncating reader of K165 itself is the first case: its OPEN waits (K159), its truncate is the server loop.

## 10. `xput`: a commutative `REDUCE_INO` becomes an exclusive exact-value PUT

Today with a lease holder on the victim (`xput`, 25340) the victim row gets `host_prep_ino_delta` (25599): a `REDUCE_INO` of nlink - 1 and ctime, which the
resolve folds into the row **as it is then** (`txn.c:2051-2085`: `nlink = max(0, nlink + d)`, `base_ctime = max`, no other field) and which `meta_write_check` does not block.

What else writes the row while the file is held open: everything in §9 that touches the inode row: truncate, publication, append completion, setattr, utimens, xattr, expiry renew, link, the lease holder's close step and
reclaim (only after nlink reaches 0). All of them go through `meta_write_batch` (honours an EXCL) or through `efs_txn_key_exclusive`/`efs_txn_key_busy` of their own, except the plain KV writers of `session.c`, `lock.c`, `put_ticket.c`, `gc.c`, `query_policy.c` which write their own key families, not the inode row. I found no path that writes a regular file's inode row and skips the check.

Can a pending reduce be lost? No, in both orders, by the apply code:
- another transaction's `REDUCE_INO` pending when our `EXCL_VALUE` arrives: `efs_txn_prepare_excl` ends with `reduces_pending` (`txn.c:449-451`) and answers BUSY. Our PREPARE is refused, nothing of ours stands, theirs resolves normally.
- ours first: `prepare_reduce_rec` (`txn.c:925-937`) refuses another transaction's reduce when an EXCL intent stands on the key (BUSY). So no reduce can be prepared while our pin stands, and none can be pending when the pin is placed. The resolve of our PUT therefore overwrites nothing that was not in the captured image.
- shared guards (`EFS_TXN_GUARD_VALUE`, session fences) conflict with an EXCL both ways (`guards_conflict`, `txn.c:448`, `:938`).
- the same transaction may hold the EXCL and a reduce on one key (`same_txid` passes in both) but step 2 puts only the EXCL there.

What the change does cost: (a) the PUT image must equal the fold above byte for byte, so step 2 exposes the fold as one function used by both the resolve and the pin and tests that `unpack(image') == fold(captured, delta)`; (b) the version sidecar: the PUT resolve bumps it as the reduce does (`res_add_ver_bump`), checked in the test; (c) a new OPEN of the leased victim is BUSY for the rename's duration (today not), ended by the K159 wait; (d) the lease holder's close step on that row is BUSY for the same few ms and retried by the GC (§9); (e) a victim with nlink 0 after the commit is reached by reclaim exactly as today. If the review finds a lease path that cannot tolerate (c) or (d), the fallback is the inode-row-less pin for `xput` only: pin the lanes, compare the row at the decision as today.

## 11. Fault hooks step 2 needs for the K126 tests

Existing, all `host_fault_hold_file(env)` (FIFO read, `raft_host.c:20182`; `EFS_FAULTS` builds):
`EFS_FAULT_RENAME_HOLD_VICTIM_FILE` (after the victim row read, 25215; K149) and `EFS_FAULT_RENAME_HOLD_CAPTURED_FILE` (after the capture, namespace images and `guard attempt begin`, before the txid, 25512; K126 `test_k126_rename_guard.py` holds every copy here, `test_k149_*` the first). `host_txn_fault_barrier` (19844) holds before DECIDE only for transactions of 64 parts or more, so it does not serve a rename.

The pin adds two windows no hook reaches, and they are the two that matter:
1. `EFS_FAULT_RENAME_HOLD_PINNED_FILE`: after the pin batch applied and before the first PREPARE. A copy held here has its pins standing: the test (a) has the caller fail with EBUSY at its deadline, (b) shows a write to the victim is **refused** while the pin stands (BUSY, not acknowledged), (c) waits for recovery to abort the standing transaction (K148, 0.5 s of silence or the 5 s age scan) or aborts it itself, (d) writes and gets it acknowledged, (e) releases the copy: its DECIDE_GUARD must find the ABORT decision or, with the decision retired, refuse on the compare. That is the late-copy case of K121 on the new shape.
2. `EFS_FAULT_RENAME_HOLD_PREPARED_FILE`: after the last PREPARE and the `ug` pin, before DECIDE_GUARD. Mutants "pin released early" (RESOLVE before the DECIDE) and "pin never released" (a coordinator that stops, as `host_test_exit("truncate-pinned")` does for truncate in `test_k121_pin_recovery.py`) need it; add `host_test_exit("rename-pinned")` at the same spot.
Keep `CAPTURED` where it is: with it before the pin, the copy held after the capture meets the exact-value pin and must be STALE after a write, which is the K126 order test as it stands.

Source-order tests that assert the shape and will need the pin added: `tests/test_k121_recapture.py:77-101` (`host_ug_capture < hold < host_ug_txid`, `host_ug_pin < host_ug_pack < host_txn_commit_ex`, `t = ug.txid < host_dent_drop_prep`: the pin batch must come after `host_ug_txid` and `t = ug.txid`, because it needs the txid and the complete `parts`, and before the first `host_dent_drop_prep`; the first assertion changes from "`host_ug_pin` before pack" to "before `host_dent_drop_prep`"), `tests/test_k149_rename_victim_order.py` (the order of the victim read and capture, unchanged by the pin) and the mutant list of `scripts/evidence/k121/guard_mutants.py` (new rows for the pin). The documents `docs/how-it-works/raft-host-map.md` ("Namespace operations") and `docs/how-it-works/settings.md` (fault hooks) gain the two hooks.
