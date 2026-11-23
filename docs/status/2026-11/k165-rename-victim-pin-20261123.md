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
