# K165 design: pin the replaced file in the first PREPARE round (Nov 23 2026)

Purpose: Task R1 step 1 for [K165](../k/K165.md) (rename over a file that is written in a loop retries about six times). A design
note by reading; no product change, no run. Verdict: DESIGN, safe by the argument below; NOTRUN (nothing measured by me).
Source read: `98791e1b8` (wave 118, branch `claude/r1-k165-rename-pin-ca8287`), `src/server/raft_host.c`, `src/meta/meta_apply/pins.c`,
`rows.c`, `src/meta/txn.c`, `src/meta/session.c`, `src/client/ops.c`. Numbers marked "X5" are from
[the K159 page](k159-rename-open-time-20261123.md); all other numbers are counts from the code.


Revision 2 (Nov 23, after the design review of `51b2d3bae`: PROCEED WITH CHANGES). Changed: the pin goes in two ordered steps (inode group first), the
own-group images live in a rename-only list, a refused attempt drops in one batch per group, the pin conflict answers BUSY (no wait), the exposure is stated, and §12 fixes the order of step 2.
Corrected: what releases a pin (§3), which code shares the capture (§2), and what a refused member of a `TXN_BATCH` leaves behind (§2).
## Answer in one paragraph

Pinning is safe and I recommend it, with the changes of revision 2. The rename already captures the victim's rows (`host_ug_capture`), but it places the first intent on them
only in the last PREPARE round (`host_ug_pin`, lanes of the other group) or in the middle of the PREPARE loop (`k_nino`, a version-keyed EXCL that an unversioned
truncate does not move), and it compares everything again at the decision. The change: before the PREPARE loop, **step A** one batch to the inode's group with exact-value
intents on the victim's inode row and its own-group lanes, one wait; **step B** after A applied, one batch with the other group's lanes. The rest of the transaction is unchanged and the DECIDE_GUARD compare stays exactly as it is
(the authority for late copies). Once A has applied, a truncate, publication, append, open, unlink or second rename of that file meets an intent and is refused with BUSY instead of invalidating
the rename. What is left of the window is the one round between the capture and step A (about 0.3 ms by X5's 2.5 ms for the whole loop, a prediction, not a measurement), and a
refused pin ends the attempt after one DROP round per group. The price is stated in §5: writers of the victim are now refused over all the PREPARE rounds, not the last two or three, and whether that
ends in a client-visible error has to be measured before the change is trusted (§12).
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

1. **Step A, the inode group, one batch, one wait**, immediately after `t = ug.txid` (the pin needs the txid and the complete `parts`), before the first `host_dent_drop_prep`:
   an `EXCL_VALUE` intent (the `host_mtime_prepare` path, 21317) on
   - the victim's inode row, expected = the captured image (`ug.plan->cmp.row`): op DEL when `!xput`, op PUT of the image folded with nlink - 1 and the ctime when `xput` (§10). This **replaces** the `k_nino` PREPARE of 25599-25604 (one intent per key per transaction);
   - every active lane of the **inode's own group**, expected = captured value (unchanged value, as for the other group's pins). The own-group lane shards join `parts` (lane 0 is the inode shard: a one-lane file adds no participant).
   Both go to one Raft group in one entry, so the log order decides: the first transaction wins the row and the loser is refused whole.
2. **Step B, the other group, one batch, one wait**, only after A applied OK: the other group's lanes, exactly today's `host_ug_pin` batch, moved up. A victim whose lanes are all in the inode's group has no step B.
3. **Where the images live (B1).** `host_ug_capture` / `efs_meta_capture_lane_pins` are shared with unlink: `host_unlink_txn` (23290, 23439) and `host_unlink_impl` (23689, 23728) call them, and `guard.has_txn = npins > 0` (22684) is what keeps a one-group
   unlink a single compare-only entry (`meta_apply.h:1263`). The own-group images therefore do **not** go into `pins[EFS_META_LANES]` (`meta_apply.h:1243`; it holds 64, the row would be the 65th). They go into a
   **rename-only list** (`struct efs_meta_pin_plan` gains `own[EFS_META_LANES + 1]` filled only when the caller passes a flag; unlink and truncate pass 0 and their plan, `npins`, `has_txn` and entries are bit-for-bit what they are now). A test asserts that an unlink of a one-group file is still one entry with no PREPARE.
4. **A refused pin ends the attempt.** `STALE` (a value moved: a free client retry, `ops.c:1820`) or `BUSY` (another transaction's intent) is returned as it is. **BUSY stays BUSY, as `host_ug_pin` does today (option b): no wait is added.**
   Then the whole transaction is dropped in **one DROP batch per group** (§3, C1).
5. A `TXN_BATCH` is not atomic: `apply_txn_batch_cmd` (3657-3679) applies every member and returns the first refusal, so a refused member leaves the **other** members' intents standing (the comment at `raft_host.c:20037` says the same for a submitted entry whose answer was refused or ambiguous). Hence "any pin
   failure, including a wait error after the entry applied, is followed by the DROP of every part", not of the failed one. DROP is by txid and idempotent.
6. The PREPARE loop, `host_ug_txid`, the reap marker, the guards (`gv`, `xdseq`) and the DECIDE_GUARD with its compare are unchanged and keep their order. The compare is **kept** (§4).
7. `xdir`, `nlink > 1`, no victim, a non-regular victim: `ug.on` is 0, nothing changes, no pin (K164/K166 paths untouched).

Why this removes the retries: a truncate or write that arrives after A has applied is refused at its own apply, so the rename's state cannot move any more; one that applied before is caught by the exact-value PREPARE (STALE) one round after the capture,
not at the decision about ten rounds after it. The window is capture-to-A.
## 3. How long the pin is held and what ends it

Held from step A's apply to the RESOLVE: all the PREPARE rounds, the DECIDE and the RESOLVE, a few ms uncontended. Ends on every path (revised after the review; each line was read):

| path | what ends it |
|---|---|
| commit | RESOLVE COMMIT batch after the DECIDE_GUARD (20289-20300) |
| a PREPARE or a pin step refused, or a wait error after the entry applied | `host_drop_parts` (20599-20620). **Today** it sends one propose-and-wait DROP per shard, in sequence, with **no decision row**; a many-lane victim would hold the remaining pins for up to about 65 DROP rounds. **C1**: one DROP batch per group in the pattern of the RESOLVE batch (one round for both groups). A DROP lost to a leader change goes to `host_fin_add(..., HOST_FIN_ABORT)` (20618), which decides ABORT at the coordinator and resolves |
| DECIDE_GUARD answers STALE | the entry itself decided ABORT; `host_fin_add(..., HOST_FIN_ABORT)` (20260) resolves |
| DECIDE answers BUSY (its wait ran out) | `host_fin_add(..., 0)` (20275) hands it to the finisher, which **reads the outcome**; with no decision `HOST_FIN_DECIDE_NS` (1 s) after the hand-off it decides ABORT (10204) |
| the issuer died | `host_recover_dead_issuers` (25806) is called from **one place**, the append-barrier retire (25892), and only for an issuer silent for `HOST_DEAD_AGE_NS` (`host_peer_silent`, 25775). Otherwise the age scan at `HOST_REC_AGE_NS`, 5 s. A writer other than an append does not drive it |
| the group's leader changes | the intents are in the log; the same recoveries find them |

What this means for a writer that does not wait on the pin. The truncate loop gives up after 16 tries, about 0.7 s (`HOST_TRUNC_LAZY_TRIES`, 23960; ladder 24012) and answers BUSY to the client (`set_inode_rc`, 24224), whose ladder is 50 ms upwards (§9). A pin held longer than that
by a **live but slow handler** is only ended by that handler's own DROP or by the finisher, not by a recovery that someone else drives; if the handler is stuck beyond about 1 s the truncate can fail where today it would have won (today nothing of the rename stands before its first PREPARE).
I did not verify that every wait of the handler ends within a bound that keeps this under the ladder; step 2 has a test for a handler stuck for more than 1 s while a truncate runs (§11) and reports the number.

No operation waits forever on a pin: the OPEN edge and the LOOKUP end after one read grant (400 ms); every other writer gets BUSY and retries on its own bounded ladder.
## 4. The invariants and the mechanism that keeps each

| invariant | mechanism after the change |
|---|---|
| K121: a request whose caller was told it failed never applies later over acknowledged writes | unchanged: the DECIDE_GUARD compare (row digest, own lane seqs) and the other-group lane pins stay as they are. A late copy's pin PREPARE refuses a moved value (STALE); a late DECIDE copy after the pins were aborted finds the decision row (ABORT stays) or, if retired, the compare refuses it (`efs_meta_apply_decide_guarded`, `pins.c:213-226`). The pin only makes a writer BUSY while it stands, so no acknowledged write can slip between a pin and its decision |
| K126: late duplicate refused; the victim compare | `host_victim_check` runs where it runs now (after the capture, before anything is proposed); the tuple is the caller's, the pin stores the capture it compared against. `tests/test_k126_victim.py`, `test_k126_rename_guard.py` hold a copy after the capture and after the PREPAREs; both stay valid because the hooks are before and after the pin, not inside it (step 2 adds a hook between the pin and the first PREPARE) |
| K131/K159: an open under a rename sees old or new | unchanged mechanism: the intent on the inode row blocks OPEN (`lease_open_guard`) and K159's wait ends at the RESOLVE. New: with `xput` the row now carries an EXCL (today a reduce), so an OPEN of a leased victim is also blocked for the rename's few ms, which is what the `!xput` case already does. The LOOKUP wait (replaced-name BUSY) is on the dentry, untouched |
| K164/K166: what rmdir guards | the dentry, dseq and `two_dseq`/`xdseq` PREPAREs and their order are untouched; the pin applies only to a regular last-link victim, never to a directory, so no rmdir witness changes |
| K149: the victim row is read after its group's ReadIndex | untouched: the pin follows the capture, the capture follows the ReadIndex |

## 5. Lock order, deadlock and the new exposure

Every PREPARE is no-wait: a conflicting intent answers BUSY at apply and the caller aborts and goes away. Nobody waits while holding an intent, so there is no wait cycle.

- **Two renames over the same victim.** Step A puts the inode row and the own-group lanes in one entry in one log, so one of them wins whole and the loser is refused whole; B follows only a won A. The two-log split of revision 1 (A wins one group, B the other) **cannot happen** between renames. The loser answers BUSY; the winner commits and the loser's retry finds the victim gone.
- **A truncate or publication that already holds its own intents** on the victim's lanes (a multi-chunk truncate pins the other group's lanes first, `host_truncate_lazy` 24104): the rename's step A (inode row, own lanes) can win, then step B meets the truncate's intents: BUSY, the rename drops A in one batch. The truncate's entry meanwhile met A's row intent and answered BUSY: **both back off**. Both retry on their ladders (truncate 2 ms upwards, client rename 2 ms upwards); a repeated collision is possible in principle and bounded by the client's eight tries. Not made worse than `host_ug_pin` against a truncate's pins today; measured in §12.
- **utimens** (K128) uses the same mechanism: the later arrival is refused, whole, by the inode-row entry.
- A victim that is also its source's hard link: `nlink > 1` or the same (ino, generation) as the source (`xist = 0`): no pin.
- A rename moving the victim (the victim is another rename's source, a `REDUCE_INO` set_parent on its row): EXCL against a pending reduce is BUSY both ways (`txn.c:449-451`, `925-937`); today the same at the `k_nino` PREPARE.
- **Starvation.** The first transaction to PREPARE wins and the other is refused once. The client's rename takes BUSY as one of eight tries with a 2 ms-and-up sleep (`ops.c:1820`) where STALE costs none, so a victim whose lanes are under another transaction's intent over and over could end the rename in EBUSY where today it takes free STALE retries for up to 8 s. **Decision taken (the review, the coordinator): BUSY as today, no wait.** A wait on an event would copy `host_lease_intent_wait` (15442-15456: re-check the refused key locally on each apply, propose once it is clear); it is not built, and the measurement of §12 says whether it is ever needed.

**The new exposure, stated plainly (C4).** Today a writer of the victim is refused only from the victim's `k_nino` PREPARE (the middle of the PREPARE loop; none at all for an `xput` victim, whose row carries a commutative reduce) and from `host_ug_pin` for the other group's lanes (the last round).
With the pin it is refused from step A, over **all** the PREPARE rounds, the DECIDE and the RESOLVE, and own-group lanes are included. In the K131 swap loop the victim is the file the reader has open: every rename now puts an
exclusive intent on the row where it used to put a reduce (`xput`) or a version-keyed EXCL. **The reader's truncate loses to the renamer instead of winning**: its OPEN waits (K159), its truncate answers BUSY and retries. The rename becomes cheaper (about one attempt instead of six), and the writer pays. Whether that ends in an error the reader's application sees (truncate EBUSY after about 0.7 s of server tries plus the client ladder, a failed open, a failed write, a read that returns BUSY: readers see the old value while the decision is UNDECIDED, `txn.h:350-357`, but a transient BUSY between COMMIT and RESOLVE is now possible on own-group lanes too; `getchunks` gives up after 4 attempts, `raft_host.c:28271`) is **not known**. It is measured on devel and on the change before the change is trusted (§12).
## 6. Cost (Raft rounds on the handler's path; by reading, untraced: §12 traces them first)

| rename | before | after |
|---|---|---|
| no victim, or a victim with nlink > 1 or a directory | P prepare rounds, 1 DECIDE, 1 RESOLVE (P = 5 to 8) | identical |
| regular victim, all lanes in the inode's group (one-lane files, the common case) | P + 2 rounds (victim row, reap marker), 1 DECIDE_GUARD, 1 RESOLVE; no pin round | step A (1) + (P + 1) rounds, 1 DECIDE_GUARD, 1 RESOLVE: **equal** (the victim-row PREPARE moves into A) |
| regular victim with lanes in the other group | P + 2 rounds + 1 `host_ug_pin` round | A (1) + B (1) + (P + 1): **equal** (A replaces the victim-row round, B is the old pin round moved up) |
| regular victim, many lanes (up to 64) | the other group's lanes (up to 32) pinned, one batch | all lanes pinned: up to 64 + the row, in two entries (A, B), and up to 63 more participants in the same RESOLVE and DROP batches: **same rounds, more bytes per entry**. Step 2 measures a 1-lane and a 64-lane victim against devel; if the many-lane case is slower, own-group lanes beyond lane 0 stay compare-only for that case |
| a failed attempt | P + 2 rounds, then STALE at the decision, the finisher aborts | A (1) + one DROP batch (1): **2 rounds** (C1; revision 1 said 2 without the batch, and today's per-shard DROP would be up to about 65 rounds) |

An uncontended rename does not get slower in rounds. The many-lane case is the one place it can in bytes, and is gated by a measurement.
## 7. Options rejected

- **Narrow or drop the decision compare.** A truncate is an acknowledged write; K126 (`test_k126_victim.py`) needs the compare to refuse a late copy.
- **Re-capture inside the handler** instead of failing: the caller's tuple no longer matches (K126), the client re-observes anyway.
- **Pin the inode row only** (the `k_nino` PREPARE as an exact-value image, first): fixes O_TRUNC and truncate loops, not a loop of writes (own-group lane `seq`); it is the fallback for the many-lane case, not the design.
- **Batch every PREPARE** (7 to 10 rounds to 2 or 3): cuts the window too and speeds every rename, but rewrites the PREPARE ordering and the K166 `two_dseq` logic that wave 118 just changed; not for this row. It composes with the pin.
- **A new "read and pin" PREPARE that returns the row image** (no window at all): needs a result payload on the PREPARE verdict (the apply-result ring carries 8 bytes) and a new wire kind; the one remaining round does not justify it.
- **A client-side wait or sleep** after STALE: forbidden (no sleep) and it would only move the retries.
- **GUARD_VALUE (shared guard) instead of EXCL_VALUE**: writers do not check shared guards (`efs_txn_key_guarded` is used by sessions and expiry, not by `meta_write_check`), so it would pin nothing.
- **Wait for the next apply and run the attempt again on a refused pin (option a, K159's pattern).** Withdrawn by the review: the project's waits are events, but this one would hide the exposure of §5 behind a new wait before it has been measured. If ever built it copies `host_lease_intent_wait`.
- **Own-group images in `pins[]`.** Rejected (B1): it turns every unlink into a transaction and overflows `pins[EFS_META_LANES]` by one.
- **One pin batch to both groups.** Rejected (C2): it allows the two-log split between renames of a two-group victim.
- **Per-shard DROPs as they are.** Rejected (B2): up to about 65 sequential rounds with the remaining pins standing.
## 8. What step 2 does, and what could still break the design

Order (the coordinator's): (1) measure devel first, §12; (2) implement; (3) measure again with the stop conditions of §12; (4) tests, mutants, the K121/K126/K131/K159/K164/K166 runs and the gate checks.

- Code: `host_ug_capture` / a rename-only capture of own-group images and an `xput` image; step A and step B before the loop in `server_raft_host_rename_at`; the victim PREPARE of 25599-25604 removed for `ug.on`; one DROP batch per group in `host_drop_parts` (it serves every transaction: its test runs the other handlers' drop paths too); the BUSY handling of §2. The decision entry, `efs_meta_apply_decide_guarded` and the wire stay unchanged.
- Tests (fail on devel): a held truncate between capture and step A is refused BUSY after A and the rename needs one attempt; guard attempts per rename with 1, 2 and 4 truncating readers (target about 1.3); a write loop on the victim; an unlink of a one-group file stays one entry with no PREPARE (B1); a refused member of a batch leaves its neighbours' intents and the DROP clears them; mutants: no pin, pin released early (RESOLVE before the DECIDE), pin never released, pin on the inode row only, own-group images in `pins[]`, DROP of the failed shard only.
- The first things step 2 answers: the real round count and round time; the 64-lane cost; the writers' errors (§12); that a pin held by a stuck handler does not fail a truncate that wins today.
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
| SETATTR chmod/chown/mode `efs_meta_apply_setattr` | `server_raft_host_setattr` (24263) | no server retry: `host_wait_verdict` BUSY reaches the client (`raft_host.c:24372`, K161), client ladder |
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

Added after the review (the sleeping writers it asked about, each read):

| writer that sleeps and retries on BUSY | line | reached by the pin? |
|---|---|---|
| truncate, server loop | `raft_host.c:24012` (`usleep(1000 << attempt)`, 16 tries) | yes: its apply meets the inode-row intent (§5) |
| client rename | `ops.c:1826` (`usleep(2000 << t)`, 8 tries) | yes: a pin refused by another transaction's intent |
| expiry policy | `raft_host.c:21901` (50 tries x 20 ms) | no: it works on the policy root's count and pver rows, which the pin does not touch; reached only through the rename's unchanged pver and dentry PREPAREs |
| client put ticket | `put_ticket_owner.c:312, 331` (`usleep(20000)`, 50 tries) | not by an intent on the victim: its BUSY is the ticket stream being full (`efs_client_put_settle_kick`); I did not find a lane-intent path (?) |
| getchunks (the read of a window) | `raft_host.c:28271-28280` (4 attempts, `usleep(1000 * attempt)`) | transiently: a committed stage resolves within a round; readers see the old value while the decision is UNDECIDED (`txn.h:350`) |
| truncate sweep | `tsweep.c:144` | a row under an intent stops the sweep, the cursor stays, a later entry retries: silent |
| append catch-up and reserve | `append.c:1051, 1249, 1284` | `meta_write_check` on the inode row, a reservation row and the cursor: BUSY verdict to the append owner (`host_append_*`), which returns BUSY to the caller (the unflushed-reservation barrier) or retries from durable state |
| client REPORT (publication) | `inode_rpc.c:3049` then `write.c:2595` | the client ladder 50 ms, 100, 200, 400, 800 ms, 8 attempts; at the end the progress call answers BUSY and the report loop counts it (`nbusy`) and sends again until its budget; how an fsync ends if the budget runs out was not traced to the application (?) |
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

Byte-exact test (required by the review): a unit test in `tests/test_meta_apply.c` builds a row with nlink 1 and a lease holder, applies a `REDUCE_INO` of {d_nlink = -1, max_ctime = c} through the resolve, and separately computes the pin's PUT image with the shared fold function; the two packed rows must be equal byte for byte, for nlink 1 and for the clamp (nlink 0 stays 0), with ctime lower, equal and higher than the row's. A mutant (the fold without the clamp; `max` replaced by assignment) must fail it.
## 11. Fault hooks step 2 needs for the K126 tests

Existing, all `host_fault_hold_file(env)` (FIFO read, `raft_host.c:20182`; `EFS_FAULTS` builds):
`EFS_FAULT_RENAME_HOLD_VICTIM_FILE` (after the victim row read, 25215; K149) and `EFS_FAULT_RENAME_HOLD_CAPTURED_FILE` (after the capture, namespace images and `guard attempt begin`, before the txid, 25512; K126 `test_k126_rename_guard.py` holds every copy here, `test_k149_*` the first). `host_txn_fault_barrier` (19844) holds before DECIDE only for transactions of 64 parts or more, so it does not serve a rename.

The pin adds two windows no hook reaches, and they are the two that matter:
1. `EFS_FAULT_RENAME_HOLD_PINNED_FILE`: after the pin batch applied and before the first PREPARE. A copy held here has its pins standing: the test (a) has the caller fail with EBUSY at its deadline, (b) shows a write to the victim is **refused** while the pin stands (BUSY, not acknowledged), (c) waits for recovery to abort the standing transaction (K148, 0.5 s of silence or the 5 s age scan) or aborts it itself, (d) writes and gets it acknowledged, (e) releases the copy: its DECIDE_GUARD must find the ABORT decision or, with the decision retired, refuse on the compare. That is the late-copy case of K121 on the new shape.
2. `EFS_FAULT_RENAME_HOLD_PREPARED_FILE`: after the last PREPARE and the `ug` pin, before DECIDE_GUARD. Mutants "pin released early" (RESOLVE before the DECIDE) and "pin never released" (a coordinator that stops, as `host_test_exit("truncate-pinned")` does for truncate in `test_k121_pin_recovery.py`) need it; add `host_test_exit("rename-pinned")` at the same spot.
Keep `CAPTURED` where it is: with it before the pin, the copy held after the capture meets the exact-value pin and must be STALE after a write, which is the K126 order test as it stands.

Source-order tests that assert the shape and will need the pin added: `tests/test_k121_recapture.py:77-101` (`host_ug_capture < hold < host_ug_txid`, `host_ug_pin < host_ug_pack < host_txn_commit_ex`, `t = ug.txid < host_dent_drop_prep`: the pin batch must come after `host_ug_txid` and `t = ug.txid`, because it needs the txid and the complete `parts`, and before the first `host_dent_drop_prep`; the first assertion changes from "`host_ug_pin` before pack" to "before `host_dent_drop_prep`"), `tests/test_k149_rename_victim_order.py` (the order of the victim read and capture, unchanged by the pin) and the mutant list of `scripts/evidence/k121/guard_mutants.py` (new rows for the pin). The documents `docs/how-it-works/raft-host-map.md` ("Namespace operations") and `docs/how-it-works/settings.md` (fault hooks) gain the two hooks.

Added after the review, the fault points the tests need:
- a hold between the pin's apply and the first PREPARE (`EFS_FAULT_RENAME_HOLD_PINNED_FILE`, above);
- `EFS_FAULT_RENAME_HOLD_CAPTURED_FILE`, kept where it is;
- an **ambiguous pin wait**: a wait error after the entry applied (a hook that makes `host_wait_refs` fail after the batch was submitted: `EFS_FAULT_RENAME_PIN_WAIT_FAIL_FILE`), which must be followed by the DROP of every part, a refused member of a batch included;
- a **DROP lost to a leader change** (an existing style of hook: `host_decide_lost_fault`, 20248; a sibling for DROP), which must end in the finisher's ABORT;
- the existing decide-guard duplicate (`host_fault_dup_entry(... "decide-guard")`, 20257);
- a **live handler stuck for more than 1 s while a truncate runs**: `EFS_FAULT_RENAME_HOLD_PINNED_FILE` held for 1.5 s with a truncate issued meanwhile; the result (truncate wins, or answers BUSY) is recorded, not asserted, until the user decides the trade.

## 12. Step 2 in the coordinator's order, and the stop conditions

1. **On devel first, on a host** (fstor007 or node9900, through the helper, record `uptime`): (a) the Raft round count per rename (a trace line per `host_prep`, the DECIDE and the RESOLVE: with a victim, without, one lane and many lanes); (b) in the K131 swap loop (`tests/test_k131_rename_open.py` driver, `scripts/evidence/k126/rename_open.py`), per mode (rdonly, wronly, trunc, creat),
   with one, two and four readers, the errors the reader sees today per operation (open, truncate, write, read), and the guard attempts per rename, 1,000 renames, three runs each. That is the baseline for C4.
2. Implement the revised design.
3. Measure the same loop again. **Stop condition**: if any reader operation that succeeds on devel fails now with a client-visible error (EBUSY from a truncate, EIO, anything else), stop and report the counts. No waits are added and no ladder is raised to hide it: whether the rename retries or the writer is refused is the user's decision.
4. Then the tests, the mutants, the K121/K126/K131/K159/K164/K166 runs and the gate checks as in the brief.
