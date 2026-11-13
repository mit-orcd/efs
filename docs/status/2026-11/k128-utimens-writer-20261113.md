# K128 utimens on a file under write: EIO for the caller and a stalled writer (2026-11-13)

## Current state

**Fixed on the branch `claude/task-ga-k121-b357d3` (tested source commit `eb4d5e95a`; no park in this branch), verified on intel2; no K row or status README touched.** K128 reproduced on devel `6290ca516` in 3 of 3 runs (the caller got EIO on 7 to 53 of 200 `utimensat` calls at 8 and 64 lanes; the writer on the other mount fell to 0 to 12 % of its alone count, its longest call 1.5 to 16 s). Both causes were confirmed by one observation each (below). Two changes in `src/server/raft_host.c`: a STALE of a regular-file utimens leaves as BUSY (the client's existing BUSY retry takes it from there: 8 rounds of 16 attempts that end at the attempt cap, not at a deadline; with STALE forced on every call the caller gets EBUSY after 76.7 s), and the images of one utimens are batched per Raft group and waited for once (`host_mtime_prepare`, `host_mtime_decide`, `host_mtime_resolve`). Result on the branch: **0 caller errors in 1,000 calls** (5 runs, 8 and 64 lanes), `utimensat` p50 11.2 ms at 8 lanes and 17.3 ms at 64 lanes (devel 23.9 and 129.5 ms), **6 Raft entries per call at any lane count** (devel 14.0 at 8 lanes, 70.2 at 64).

**Not fixed, and a built park did not fix it (see "Park, built and not merged"; the park is on the side branch `claude/task-ga-k128-park`, not here): the writer beside a continuous utimens loop is still slow.** It completed 0.04 to 0.48 of its alone count at 8 lanes and 0.08 to 0.15 at 64 lanes (below half in 9 of 10 runs; devel 0.00 to 0.12). What the remaining cost is, is open: the earlier reading (the client's pause of `50 ms << min(attempt, 4)` per BUSY answer) was tested by the park, which removed the BUSY answers and left the writer no faster, so the pause is not the cause. The next step is a measurement of where the writer's time goes. The page keeps the K128 caller fix (no EIO, one batched entry per group) as the result of this branch. M3 (abort after a refused member removed) is killed by the unit test only; the gate cannot see it (12 of 12 passes on that build) and gets no more work.

## Reproduction on devel (step 1)

Script: [`scripts/evidence/k121/utimens_cost.py`](../../../scripts/evidence/k121/utimens_cost.py) (bounded now, see below), host intel2 (8 cores, load 0.1), three loopback daemons on TCP, leaders on node 3, mount 1 calls `utimensat`, mount 2 writes `pwrite` 128 KiB + `fsync` in a loop on the same file (made by the writer's mount); `--calls 200`. Devel tree `6290ca516` built on intel2. Tables of the 3 runs (raw `~/efs-artifacts/taskGA-20261113-k128/step1/`, see the hash section):



| active lanes | utimensat p50 ms | p95 ms | max ms | Raft entries per call |
|---|---|---|---|---|
| 1 | 9.9 | 12.2 | 14.2 | 5.9 |
| 8 | 23.8 | 26.2 | 28.8 | 14.0 |
| 64 | 129.6 | 134.8 | 139.3 | 70.3 |

| lanes | run | utimens failed (of 200) | first errno | writer ops beside | writer ops alone | fraction | writer errors | writer longest ms | BUSY answers |
|---|---|---|---|---|---|---|---|---|---|
| 8 | 1 | 18 | OSError(5, 'Input/output err | 34 | 400 | 0.09 | 0 | 2325 | 19 |
| 8 | 2 | 22 | OSError(5, 'Input/output err | 43 | 398 | 0.11 | 0 | 1522 | 22 |
| 8 | 3 | 7 | OSError(5, 'Input/output err | 17 | 401 | 0.04 | 0 | 3124 | 16 |
| 64 | 1 | 42 | OSError(5, 'Input/output err | 193 | 1947 | 0.10 | 0 | 11938 | 37 |
| 64 | 2 | 15 | OSError(5, 'Input/output err | 65 | 2044 | 0.03 | 0 | 10324 | 39 |
| 64 | 3 | 35 | OSError(5, 'Input/output err | 161 | 2378 | 0.07 | 0 | 11134 | 37 |


The spin the coordinator asked about: in the old script the writer thread was not a daemon and was stopped only on the normal path, so an exception in the main thread (or a vanished work directory) left a thread looping on failed `pwrite`s at 100 % CPU. Now the thread is a daemon, stops after 200,000 operations or 50 errors, and the stop event is set in a `finally`; `--runs`, `--b-lanes` and `--no-c` were added; `K128_KEEP=1` keeps the work directory.

## The two causes (step 2), one observation each

Temporary tracing in a copy of devel (diff: `step2/obs-patch.diff`; one 8-lane run with 26 failed utimens calls and 49 writer operations).

1. **Caller EIO.** The server logged `host_regular_mtime rc=-14` (STALE) 26 times, each from a *lane* image's PREPARE in `efs_meta_execute_mtime` (`step2/cause1-server-stale.txt`: `prepare image=N of 9 rc=-14 (lane)`), and the caller saw 26 EIO. `host_regular_mtime` returned the status unmapped (the APPEND path maps STALE to BUSY: `return rc==EFS_ERR_STALE?EFS_ERR_BUSY:rc` after the append abandon and in the reserve), `stale_retryable` in `src/client/inode_rpc.c` lists only CREATE, UNLINK, LINK and RENAME_AT, so a SETATTR STALE is returned as it is, and `efs_rc_to_errno` (`src/client/efs_fuse/namespace.c`) has no case for STALE: default `-EIO`. Zero retries. Reading confirmed.
2. **Writer stall.** `host_mtime_prepare` called `host_prep_raw` with no reference, so each image was its own proposal and wait; the first PREPARE to the last RESOLVED took p50 20.9 ms (max 30.3) for 9 images at 8 lanes (`step2/cause2-intent-duration.txt`, 375 calls). The writer mount logged 22 BUSY answers to `REPORT_CHUNKS` (type 67), paused 200, 400 and 800 ms (`50 ms << attempt`), 4.9 s in all in a 4.8 s run (`step2/cause2-writer-busy-pauses.txt`). Reading confirmed.

## Change (step 3)

- `host_regular_mtime`: `return rc == EFS_ERR_STALE ? EFS_ERR_BUSY : rc`, after the partly prepared transaction was aborted as before (`efs_meta_execute_mtime` decides ABORT and resolves on the first refused PREPARE). The client's BUSY retry re-runs the whole call from a new capture: the SETATTR loop in `inode_rpc.c` makes up to 8 rounds (it stops early only if the thread-local caller deadline is past, checked between rounds), and each round is an `rpc_send_recv_shard` with `deadline_ms = 0`, so it makes 16 attempts and ends at the attempt cap (`retry-stop ... reason=attempt-cap` on stderr), not at a deadline. **With STALE forced on every call the caller gets `EFS_ERR_BUSY`, which the mount maps to `EBUSY`, after 76.7 s (worst case; measured in review).** Earlier text said the retry runs inside the caller's deadline; for this path it does not, and no deadline is added in this round. No new retry loop on the server.
- Batching: `struct host_mtime_ctx` holds the images in a `host_txn_batch` (one TXN_BATCH entry per Raft group, a lone command unbatched). `host_mtime_decide` flushes at COMMIT, waits for every ref once (`host_wait_refs`), and turns a COMMIT whose PREPAREs did not all apply (a refused member, a failed proposal, a failed wait) into ABORT + RESOLVE, as `host_append_reserve_decide` does; ABORT proposes nothing buffered. `host_regular_mtime` drops the batch on every exit. The session owner row is prepared as one of the batched images, as K132's shared exact-value guard (`EFS_TXN_GUARD_VALUE`) when its bytes are rewritten unchanged (`host_owner_row_unchanged`), and as an exclusive value only when they change. Unlike the append reserve nothing is prepared synchronously first: any order of the compares is equivalent because each PREPARE is an exact-image compare and a failure aborts all.
- Maximum batch: 66 images (owner, inode row, 64 lanes), so at most 66 commands per file and 33 to 66 per group, under the 96 of a TXN_BATCH: one entry per group. The staged publication unit's single wait (`host_pub_unit_commit`) was not reused: it commits through `host_txn_commit`, a different DECIDE path; one wait for both groups' entries is what `host_wait_refs` does here anyway (it waits per group, in sequence, after both were proposed).
- RESOLVE: `host_resize_resolve` already sends one batched entry per group (`host_txn_batch` with cohort); confirmed from the code and by the entry counts below (6 per call).
- No new PREPARE kind, no change to what an apply compares, no new lock order, no transaction-layer test changed; no stop condition of the design fired.

## Tests (step 4)

- Gate [`tests/test_k128_utimens_writer.py`](../../../tests/test_k128_utimens_writer.py) (test-long, budget 25 s = 1.25 x 18.0 s slowest of three solo runs rounded up to 5 s): two mounts, a writer rewriting an 8-lane file, `utimensat` for at least 200 calls and 8 s; every utimens returns 0, no writer error, writer completes at least 0.02 of its alone rate (a liveness bound: that fraction is decided by one client pause in a 3 s window, branch 0.04 to 0.48, so it is not a rate check). On devel it failed in the two runs made (12 and 2 of 100 calls, an earlier 100-call/3 s version); the step 5 devel runs show 0 failed in 1 of 5 at 8 lanes (run 2), so the gate can pass on devel in about 1 of 5 runs; the mapping mutant below is failed by it in 3 of 3.
- Unit [`tests/test_mtime_prepare_batch.py`](../../../tests/test_mtime_prepare_batch.py) (fast suite): N = 1, 2, 8 and 66 images, all in one group and split over both: the same PREPARE commands as the one-proposal-per-image reference, one entry per group, one wait per group; STALE/BUSY in the first or second entry, a failed proposal and a failed wait end in a durable ABORT and RESOLVE with nothing buffered; an ambiguous COMMIT stays COMMIT; ABORT before the flush proposes nothing. It compares at the level of the proposed commands; the intents and resolved rows themselves are the transaction layer's (`tests/test_txn`, unchanged and passing) and the live gate's.
- Mutants, each alone (`scripts/evidence/k128/mutants.sh`): see the table.

Mutants (each alone, on the final tree; unit = `tests/test_mtime_prepare_batch.py`, gate = `tests/test_k128_utimens_writer.py` three runs; rc 1 = killed; raw `mutants2/`, first round with the count-based gate `mutants/`):

| mutant | unit | gate runs | killed by |
|---|---|---|---|
| STALE-to-BUSY mapping removed | 1 | 1, 1, 1 (9, 12, 16 of about 680 calls failed EIO) | unit (the source assertion) and the gate |
| batching removed (each image its own proposal and wait) | 1 | 0, 0, 0 (the mapping alone ends the EIO; the writer kept 0.14 to 0.51) | **the unit test only** (entry count); no gate or measurement run here separates it, the step 5 table does (entries per call, p50) |
| abort after a refused batch member removed | 1 | 0, 0, 0 | **the unit test only**; a refused member needs a STALE or BUSY from one PREPARE of a batch, which the gate meets only rarely and then the mapping has already turned it into a retry |


## Measurement, branch against devel, alternating, 5 runs each (step 5)

Same script and host as step 1 (`--lanes 1,8,32,64 --b-lanes 8,64 --calls 200`), run order devel, branch, devel, ... (raw `step5/`). Entries per call: the leader's commit-index delta over 10 calls. Expected from the design: about 8 entries and the intents held for two waits; measured 6 (the PREPAREs of a group are one entry, the DECIDE one, the RESOLVE one per group).

### branch (5 runs)

| active lanes | utimensat p50 ms | p95 ms | max ms | Raft entries per call |
|---|---|---|---|---|
| 1 | 6.7 | 9.0 | 10.7 | 4.0 |
| 8 | 11.2 | 13.2 | 14.4 | 6.0 |
| 32 | 15.2 | 18.7 | 21.1 | 6.0 |
| 64 | 17.3 | 20.7 | 22.4 | 6.0 |

| lanes | run | utimens failed (of 200) | first errno | writer ops beside | writer ops alone | fraction | writer errors | writer longest ms | BUSY answers |
|---|---|---|---|---|---|---|---|---|---|
| 8 | 1 | 0 | - | 13 | 204 | 0.06 | 0 | 2326 | 6 |
| 8 | 2 | 0 | - | 129 | 306 | 0.42 | 0 | 720 | 11 |
| 8 | 3 | 0 | - | 93 | 262 | 0.35 | 0 | 324 | 13 |
| 8 | 4 | 0 | - | 7 | 197 | 0.04 | 0 | 1524 | 8 |
| 8 | 5 | 0 | - | 147 | 308 | 0.48 | 0 | 720 | 13 |
| 64 | 1 | 0 | - | 55 | 371 | 0.15 | 0 | 728 | 23 |
| 64 | 2 | 0 | - | 41 | 352 | 0.12 | 0 | 2331 | 17 |
| 64 | 3 | 0 | - | 54 | 358 | 0.15 | 0 | 729 | 22 |
| 64 | 4 | 0 | - | 25 | 330 | 0.08 | 0 | 728 | 21 |
| 64 | 5 | 0 | - | 24 | 319 | 0.08 | 0 | 1530 | 16 |

### devel (5 runs)

| active lanes | utimensat p50 ms | p95 ms | max ms | Raft entries per call |
|---|---|---|---|---|
| 1 | 9.8 | 12.2 | 14.4 | 5.9 |
| 8 | 23.9 | 26.5 | 28.9 | 14.0 |
| 32 | 67.2 | 71.6 | 74.4 | 38.2 |
| 64 | 129.5 | 134.5 | 140.3 | 70.2 |

| lanes | run | utimens failed (of 200) | first errno | writer ops beside | writer ops alone | fraction | writer errors | writer longest ms | BUSY answers |
|---|---|---|---|---|---|---|---|---|---|
| 8 | 1 | 20 | OSError(5, 'Input/output err | 36 | 403 | 0.09 | 0 | 2321 | 17 |
| 8 | 2 | 0 | - | 1 | 401 | 0.00 | 0 | 4735 | 8 |
| 8 | 3 | 14 | OSError(5, 'Input/output err | 26 | 400 | 0.07 | 0 | 2322 | 14 |
| 8 | 4 | 10 | OSError(5, 'Input/output err | 18 | 401 | 0.04 | 0 | 2323 | 14 |
| 8 | 5 | 6 | OSError(5, 'Input/output err | 10 | 405 | 0.02 | 0 | 3934 | 10 |
| 64 | 1 | 28 | OSError(5, 'Input/output err | 131 | 2040 | 0.06 | 1 | 16004 | 39 |
| 64 | 2 | 41 | OSError(5, 'Input/output err | 194 | 1982 | 0.10 | 0 | 9522 | 39 |
| 64 | 3 | 53 | OSError(5, 'Input/output err | 232 | 1912 | 0.12 | 0 | 13542 | 35 |
| 64 | 4 | 37 | OSError(5, 'Input/output err | 157 | 1972 | 0.08 | 0 | 15144 | 37 |
| 64 | 5 | 42 | OSError(5, 'Input/output err | 193 | 1992 | 0.10 | 0 | 7150 | 38 |


Stop conditions of step 5: no caller EIO and no writer error on the branch (5 runs each: met; devel had one writer error, in 64-lane run 1: the writer's close, `writer errors 1`); the writer beside the loop is below half of its alone count in 9 of 10 branch runs: **fired**, reported above.

## Merged round: K132 and devel `eeadf00d3` on the K128 branch (amd)

**Purpose and verdict.** The K128 branch carries K132 (`b6b197aaa`, `c5b7825f1`) and devel `eeadf00d3` (wave 91) merged; tested head `70eff1976`. **PASS** for the verification list below; the gate flaked once in a killed earlier run (below); the writer-stall stop condition of step 5 still stands (a design note above, nothing built).

**Resolution (five lines).** (1) `host_mtime_prepare` keeps the K128 buffering (per Raft group, one entry, one wait, COMMIT becomes ABORT when a member did not apply). (2) Per image it takes K132's routing: the session row rewritten with its own bytes is an `EFS_TXN_GUARD_VALUE` image (4 + length bytes), every other image `EFS_TXN_EXCL_VALUE`; the owner row is the first image the capture hands over. (3) K132's synchronous `host_mtime_prepare` is removed; `host_owner_row_unchanged` is shared with the append path. (4) The batch code now sits next to `host_regular_mtime`, so the slice of `tests/test_append_prepare_batch.py` (owner helper to `host_append_authority`) stays contiguous. (5) The hashed CREATE routing is not touched and has no new test; no shared helper with utimens.

**A guard image in the batch.** It is packed with `host_prep_raw_pack` like the others, proposed in the same `TXN_BATCH` entry, and its verdict is read by `host_wait_refs` with the others. A refused member (guard or exclusive) makes `host_mtime_decide` turn COMMIT into ABORT and RESOLVE. Covered by `tests/test_mtime_prepare_batch.py` (owner guard in a batch of 8, one group and split; STALE at each entry; a changing session row stays exclusive).

**Mixed kinds in one entry (apply level, `tests/test_txn_batch_mixed.py`, in `make test`).** One PREPARE entry with the session row as a guard image and exclusive images for the inode row and lanes, run through the production `apply_txn_batch_cmd` and `apply_txn_cmd` over a memory KV. Written: with every member applied, the guard record stands on the session row, the other rows hold exclusive intents, and COMMIT leaves neither and writes the values. With one member refused (an image moved after the capture), **the entry's verdict is the first non-OK member, but the other members are still applied**: their intents and the guard are written, nothing is written for the refused member, and the decision ABORT plus RESOLVE removes every intent and the guard and changes no row. A refused guard (the session was fenced) leaves no guard record and the exclusive members still wrote intents, which ABORT plus RESOLVE cleans. Two facts follow. (1) One refusal does not refuse the whole entry, so a refused utimens always needs its ABORT plus RESOLVE; `host_mtime_decide` turns the COMMIT into that. (2) Two sessions can each win one group (opposite arrival order in the two groups) and both abort, with no winner and nothing left standing; the client retries both. A PREPARE entry that applies after its ABORT RESOLVE leaves the guard and an intent standing until a recovery RESOLVE (`efs_txn_scan_pending` finds them).

**Mutants on the merged tree** (amd, `scripts/evidence/k128/mutants.sh`, gate 3 runs each):

| Mutant | Killed by |
|---|---|
| STALE-to-BUSY mapping removed | unit test (source assertion), and the gate 3 of 3 (10, 18, 32 of about 3,250 calls failed EIO) |
| batching removed | unit test `test_mtime_prepare_batch.py` (the gate passes 3 of 3) |
| abort after a refused batch member removed (M3) | unit test `test_mtime_prepare_batch.py` (deterministic). The gate does **not** kill it reliably: the earlier gate failures on the writer fraction were the unfixed stall, not the mutant (the review's reading of them was right), and with the final extra utimensat plus readback in the gate it passed 12 of 12 runs on the M3 build (6 with a getattr after each call). The review's live probe got EBUSY on that final call in 1 of 3 runs, so the property is rare and the gate does not catch it |
| owner row exclusive again in utimens | unit test (`test_mtime_prepare_batch.py` and `test_append_owner_guard.py` both fail) |
| owner row left out of the batch | unit test `test_mtime_prepare_batch.py` and `test_append_owner_guard.py` |
| STALE-to-BUSY return dead-coded, text kept (M16, `stale_dead_coded`) | unit test `test_mtime_prepare_batch.py` (the new `host_regular_mtime` case calls the real function with a STALE executor), and the gate 2 of 2 (7 and 35 EIO of about 3,300) |
| COMMIT without proposing the batch (M10, `commit_without_flush`) | unit test `test_mtime_prepare_batch.py`, and the gate 2 of 2 through the readback (every call returned 0, the set times did not read back) |
| second image forced to the guard kind (M9, `image2_forced_guard`) | unit tests `test_mtime_prepare_batch.py` and `test_append_owner_guard.py`; the gate 2 of 2 fails at the first calls (EBUSY after 76.7 s each) inside its 150 s wall bound instead of hanging |

**Exit codes (amd, tree `70eff1976`, all 0):** `make -j16`, `make test-bins`, `make -j16 tests/faults/efsd`, `make test`, `test_make_test_recipe.py`, `./tests/test_txn`, `./tests/test_meta_apply`, `./tests/test_append_transaction`, `./tests/test_session_fence_guard`, `test_append_owner_guard.py`, `test_mtime_prepare_batch.py`, `test_k129_idle_appender.py`, `scripts/tests_for.py server/raft_host --run`, `scripts/tests_for.py meta/txn --run`, the gate five times (writer fractions 0.18, 0.07, 0.03, 0.15, 0.25), `tests/sanitizer_check.sh asan`, `tsan`. An earlier run on `63d55ae6b` (before the devel merge, killed when devel moved, `round1-pre-devel-merge/`) had gate run 1 fail (fraction 0.01, one 5.5 s client pause; the other four passed): the gate bound 0.02 is a liveness bound and flakes while the stall is unfixed.

**Timing, 3 alternating pairs, branch against devel `eeadf00d3`** (amd; the 1-minute load before each run was 2.2 to 4.8, above the asked 2: not met, the runs follow the sanitizer and mutant runs on the same host; `verify/rc.txt`):

| lanes | utimensat p50 ms branch / devel | Raft entries per call branch / devel | caller errors (of 600) branch / devel | writer fraction of alone, 3 runs, branch | devel |
|---|---|---|---|---|---|
| 8 | 2.4 / 5.5 | 6.0 / 14.0 | 0 / 10 | 0.00, 0.30, 0.19 | 0.00, 0.02, 0.02 |
| 64 | 3.0 / 29.5 | 6.0 / 70.0 | 0 / 28 | 0.03, 0.09, 0.16 | 0.00, 0.02, 0.02 |

Branch: **0 caller errors in 1,200 calls** (200 per run, 3 runs, 2 lane counts, both parts). The writer beside the loop is still far below half of its alone rate (run 1 at 8 lanes completed no operation in the window): the stall above.

Raw output on amd: `~/efs-artifacts/taskGA-20261113-k128-merged/` (`verify/`, `mutants/`, `step5/`, `round1-pre-devel-merge/`), `SHA256SUMS` there (its sha256 is `aff2037af98ac468b85476d656f54880589509cfddb90ff70ffa59207754ead6`, the artifact tree without the mutant work copy); not committed.

## Gate change, intent duration and the park question (round 3)

**Gate.** `tests/test_k128_utimens_writer.py` asserted a writer fraction of at least 0.02 and flaked on a correct tree (once in the merged round, and one timing run had 0.00). It now asserts only what K128 fixes: every `utimensat` returns 0, the writer has no error, and the writer completed at least one operation after the utimens loop ended (a dead writer is caught). The fraction is printed. The fraction check is argument `stall` of the same script, run through `tests/test_k128_writer_stall.py`, which is **not wired** and listed in `NOT_WIRED` of `tests/test_make_test_recipe.py` ("K128 writer stall, open"; the recipe check cannot list a wired script, hence the wrapper); it is the reproducer of the open stall. Budget row 25 s to 20 s (alone phase 4 s to 2 s; three solo runs on intel1 16, 15, 16 s, x1.25 = 20 s).

**Gate runs on intel1, tree `ef8f09fb2`, host intel1 (8 cores), 10 on the branch and 3 on devel `eeadf00d3`** (run 8 appears twice: the first run, before the load rule, and a rerun; 1-minute load at the start: runs 1 to 7 and the first run 8 were not recorded, the host was at 0.0 to 2.2 then; later runs as listed):

| run | tree | 1-min load | utimens failed | writer fraction (printed) | rc |
|---|---|---|---|---|---|
| 1 to 7 | branch | not recorded | 0, 0, 0, 0, 0, 0, 0 (of 640, 503, 754, 598, 630, 601, 610) | 0.09, 0.26, 0.00, 0.15, 0.13, 0.22, 0.17 | 0 x 7 |
| 8 (first) | branch | not recorded | 0 of 631 | not kept | 0 |
| 8 (rerun) | branch | 1.70 | 0 of 636 | 0.15 | 0 |
| 9 | branch | 1.89 | 0 of 670 | 0.09 | 0 |
| 10 | branch | 1.59 | 0 of 609 | 0.19 | 0 |
| 1 | devel | 1.89 | 26 of 339 | 0.07 | 1 |
| 2 | devel | 1.96 | 36 of 332 | 0.09 | 1 |
| 3 | devel | 1.63 | 18 of 341 | 0.05 | 1 |

The branch passes 10 of 10 (the gate does not depend on the fraction; 0.00 in run 3 passes because the writer completed an operation after the loop). **Devel fails 3 of 3 on caller errors** (EIO). Raw: `~/efs-artifacts/taskGA-20261113-k128-gate/` on intel1, `SHA256SUMS` there, its sha256 `326f04e0ba8dd3652c08810b5e7979d37a3909995576163e382eb9ecdece10de`.

**How long an intent stands now (with batching).** A trace build of the branch (log line in `host_mtime_resolve`; not committed) on intel1 under the gate workload (8 lanes, writer beside), 546 calls: from the first image prepared to `host_resize_resolve` returned (it waits for the RESOLVE apply on the leader), **p50 9.1 ms, p95 12.7 ms, max 30.3 ms**; the span from the batch flush is the same to 0.1 ms, since the images are only buffered before the flush. Before batching (intel2): p50 20.9 ms, max 30.3 ms. Raw `obs/intent-us.txt` in the artifact directory.

**Option (i), what a parked REPORT holds (as analysed before building; built on the side branch only).**
- BUSY is known only after staging: `host_pub_unit_commit` flushes the batch (`raft_host.c:24471`) and waits for the verdicts (`:24474`); the chunk stage rows are already installed, and the unit ends in `host_pub_unit_abort` (`:24501`, `:24520`). **A park at that point would hold a staged unit; it is not usable.**
- The park point is before staging: after the inode row is read (`:24400`) and before `host_pub_unit_txn` and any PREPARE (`:24405`), by reading the inode-key intent (`efs_txn_key_busy`, `txn.c:265`). There the unit has taken nothing in Raft: no entry, no stage row, no intent.
- What the REPORT does hold: its handler thread and the PENDING receipt slot of its publication identity (`efs_receipt_run`, `src/common/request_receipt.c:186`; a resend of the same identity joins it for up to 5 s, `g_report_receipt_join_ms`, `raft_host.c:25103`). It holds no lock and not the log hold: `host_report_release` (`:25011`) runs before `host_pub_units_publish` (`:25035`, and the code comment there says the units must not be covered by the hold). The session admission mutex is released inside `host_report_session_admit` (`:17719`). Units run one after another, so a REPORT parks at most once per unit.
- A race stays: an intent taken between the read and the PREPARE gives the old BUSY, and the client's loop is the fallback.

**What wakes it, and a leader change.** The intent is deleted by the RESOLVE apply (`raft_host.c:3328`, `efs_meta_apply_txn_resolve`), which every member applies, including a former leader; so a handler parked on a node that lost leadership is woken by its own apply. It then re-checks (the read, then the PREPARE path), which answers NOT_PRIMARY when the node is no longer the leader, and the client redirects as it does today. If the node is cut off and never applies the RESOLVE, only the bound ends the park. The apply knows the txid and shard, not the inode, so the wake is per shard (waiters re-check) or the apply returns the cleared keys.

**Where its bound comes from.** Searched: the connection frame carries a type and a status (`efs_recv_msg_into`, `protocol.h:1976`) and `struct efs_msg_report_chunks` (`protocol.h:1938`) carries export id, count, flags and inode count; no deadline or budget travels to the server. The client's deadline is a thread-local (`efs_client_rpc_deadline_ms`, `src/client/inode_rpc.c`) and is never sent. So the bound needs **a new REPORT field** (the client's remaining budget in ms, filled where the request is built, `inode_rpc.c:3883`; fresh clusters only). A fixed server cap is the last choice and is not proposed.

**Not verified.** The wake on a former leader (read from the code, not run); the receipt table's capacity when many REPORTs park; the call latency beside the trace build; whether the intent time seen by a REPORT equals the leader-side span measured (the REPORT also waits for its own apply).

## Writer stall, options

Design note only; nothing is built. The user's rule is no sleeps: fix the algorithm. The remaining stall is the writer's REPORT meeting a utimens intent and being told to come back later by a fixed schedule.

**Where the BUSY comes from.**
1. The REPORT handler (`src/server/handler.c:1283`, `EFS_MSG_REPORT_CHUNKS`) calls `server_raft_host_report_receipted` (`raft_host.c:25296`), which stages each publication unit in `host_pub_unit_commit` (`raft_host.c:24499`): one `EFS_TXN_PUBLISH` PREPARE per chunk key and, last, one on the inode key.
2. The inode-key PREPARE is `pub_pin_prepare` (`src/meta/meta_apply/pub_stage.c:309`). Its first act is `efs_txn_key_exclusive` (`pub_stage.c:331`, defined at `src/meta/txn.c:249`), which returns `EFS_ERR_BUSY` whenever an intent row stands on the inode key.
3. The utimens transaction holds exactly such an intent: its inode image is an `EFS_TXN_EXCL_VALUE` PREPARE. The unit's verdict is BUSY, the unit aborts, and the reply status is `EFS_INODE_RPC_BUSY` (`rc_to_inode_status` sets the status from the unit's rc, `raft_host.c:7002`; `host_report_status_rc`, `raft_host.c:25256`, is the reverse map, status to rc, used on the forwarded path).
4. The client sleeps `50 ms << min(attempt, 4)` (`rpc_writer_retry_pause`, `src/client/inode_rpc.c:1860`; called from the REPORT loop at `inode_rpc.c:3500`) and resends the same publication.

**How long the intent stands.** Before batching: first PREPARE to last RESOLVED p50 20.9 ms, max 30.3 ms (9 images, 8 lanes, `step2/cause2-intent-duration.txt`). After batching I did not measure the intent alone; its upper bound is the whole call, `utimensat` p50 11.2 ms at 8 lanes and 17.3 ms at 64. The first pause (50 ms) is therefore 3 to 5 times the wait it covers, and a loop that takes a new intent every 11 to 17 ms meets the resend again with high probability, which doubles the pause up to 800 ms.

**Option (i): the server holds the REPORT until the intent resolves.**
- Mechanism: park the handler before staging (a pre-check with `efs_txn_key_busy`, `txn.c:265`, on the inode key) and re-run when woken. Reuses the lock-wait park and wake: `struct host_lock_wait`, `h->wait_mu`, a per-waiter condition variable, `lock_wait_signal_locked` (`raft_host.c:17038`, a wake per inode); the lock-wait loop (`raft_host.c:17135` to `17175`) is the pattern for registering a waiter; its lost-wake guard is a 50 ms timed wait (`HOST_LOCK_WAIT_MS`, `raft_host.c:17160`), which the park does not copy: it checks under the mutex the wake takes.
- New state: a wait kind in that list for "inode key has an intent", and a signal where the intent is deleted: the RESOLVE apply (`raft_host.c:3328`, `efs_meta_apply_txn_resolve`), which today knows the txid and shard, not the inode, so it must hand back the keys it cleared (or the signal fires per shard and waiters re-check). A bound is needed: `struct efs_msg_report_chunks` (`protocol.h:1938`) carries no deadline, so either a new request field (a wire change; allowed, no compatibility) or a fixed server cap. The cap must not be a sleep: it only guards a lost wake and an intent of a lost coordinator, which the recovery scan clears after an age gate (K43, `pub_stage.c:256`).
- Cost: one handler thread parked per blocked REPORT, for about one intent lifetime (10 to 20 ms). No extra round trip. The writer's REPORT completes in about the intent time instead of 50 ms or more.
- Risk: what the parked handler holds while it waits (the report-session admission credit and `host_report_session_parallel`, `raft_host.c:17707`) has not been checked; `wait_mu` lock order against the apply thread; a wake race (resolve between pre-check and park) is closed by registering before the check. The PREPARE-time BUSY can still occur after a successful pre-check (an intent taken in between), so the client's BUSY loop stays as the fallback.

**Option (ii): the client resends at once when the server names the blocker and its decision arrives.**
- Mechanism: the BUSY reply names the blocking txid; the client sends a "wait for decision of txid" request and resends when it answers. Reuses the client's REPORT BUSY loop (`inode_rpc.c:3485` to `3535`: same identity, same coordinator, same attempt and deadline bounds, the pause replaced by the wait) and the decision row (`efs_txn_decision_get`, as used at `pub_stage.c:278`) as the test, with the finisher (`host_fin_thread`, `raft_host.c:9825`) as the signal point.
- New state: a txid field in the BUSY reply (`struct efs_msg_inode_reply` has no spare field that I verified), one new message type and its handler, and a waiter table keyed by txid on the server. The client's wait is bounded by its own deadline, which it already has.
- Cost: one extra round trip per BUSY, no handler thread held, and the waiter table is new code of the same size as (i)'s wait kind. Larger than (i) because it adds a protocol message.
- Risk: the intent row does not carry the txid in a form the PUBLISH path reads today (the `efs_txn_key_exclusive` check only tests presence); a decision-complete txn still has its intent until RESOLVE applies, so a resend right after the decision can meet the intent again unless the wait is on the resolve, which is option (i)'s signal point.

**Rejected here.** A shorter or flatter client schedule is a change to a sleep, not to the algorithm, and is the ruling the user already holds. Making the utimens inode image a shared guard changes what an apply compares (it writes the row), which the K128 brief lists as a stop condition. Shortening the intent further is mostly done: batching took it from N + 1 waits to one.

**Recommendation.** Option (i), with the pre-check park placed before staging and a wire deadline field in the REPORT request as the bound. It needs no new message type, needs one park and wake whose lost-wake guard is a check under the mutex the wake takes (not the lock wait's 50 ms re-poll), and it removes the stall at its source for every writer that meets any short intent on its inode, not only utimens. Build it only after the open check above (what a parked REPORT holds). The decision is the coordinator's and the user's.

## Park, built and not merged (park round, intel1 and intel2)

**This section is evidence only. The park lives on the side branch `claude/task-ga-k128-park` (head `6d2c79be4`), which is never merged; `claude/task-ga-k121-b357d3` carries K128 without it (no `budget_ms` field, no `host_pub_park`, no `tests/test_report_park.py`, no park scripts: `park_measure.sh`, `park_summarize.py`, `park_trace_patch.py` are on the side branch too). The coordinator decided not to merge it: the writer is no faster.**

**Verdict: the park is built and tested, and it does not fix the stall. Not wired as a gate; K128's caller fix stands.** Purpose: the writer on another mount beside a continuous `utimensat` loop. Source: tested tree `0c5de6d90` (`claude/task-ga-k121-b357d3`); the measured arm is the same code without the DROP wake (`0062df8ea`, code identical otherwise), the base arm is `f1254f98a` (the K128 fix and devel `68b17b005`, no park). Both arms carry `scripts/evidence/k128/park_trace_patch.py` (stderr counters only).

**What was built.**
1. `struct efs_msg_report_chunks.budget_ms` (`protocol.h`): the client's remaining deadline, refreshed on every send (`rpc_report_budget_ms`, `inode_rpc.c`); 0 means never park. The server keeps it in a thread-local set by the handler. No fixed server constant, no sleep, no timer thread.
2. `host_pub_park` (`raft_host.c`): checks the inode key for a standing intent (`efs_txn_key_exclusive`), and if there is one waits on one condition variable under its own mutex until the intent is gone, the budget is spent, or the member stops; then answers NOT_PRIMARY if this node no longer leads the inode group. The wake is `host_park_wake` after the RESOLVE apply and after the DROP apply (`apply_txn_cmd`). The check, the `parked` count and the wait all happen under the mutex the wake takes, so a RESOLVE before the wait is seen by the check and one during it by the broadcast. It holds a handler thread and the PENDING receipt slot, no lock, no log hold, no Raft entry, no staging.
3. Cap: `HOST_PARK_CAP = EFS_SERVER_MAX_CONNS / 16 = 256` parked REPORTs at once (the server runs one thread per connection, at most `EFS_SERVER_MAX_CONNS` = 4096); beyond it the REPORT goes on and answers BUSY as before. A non-REPORT request is served by its own connection thread and does not touch the park (by construction; not run with the cap full).
4. **Where it parks.** First placed in `host_pub_unit_commit` (the multi-chunk unit path); a live trace showed no parks, because the writer's single-chunk REPORT takes the ordinary publication path, where the BUSY comes at the apply of the publication entry. It now parks at the start of `server_raft_host_report`, before the ReadIndex, the session admission and the log hold, with the budget shared by the files of one REPORT; the unit-commit park stays for a unit whose intent is taken later. `tests/test_report_park.py` asserts both orders.
5. Receipt (condition 5): `efs_receipt_run` (`request_receipt.c:233`, `:239` to `:247`) answers a resend of a PENDING identity with BUSY (`EFS_RECEIPT_WAITING`) after its 5 s join and never runs a second copy while the first is PENDING; the slot is released when the park ends. Tested with the real receipt table (resend while parked: WAITING, one run; after the end: REPLAY).

**Tests** (`make test`, `tests/test_report_park.py`, 30 s row): budget 0 and no intent do not park; a RESOLVE before the wait and one during it end it; a wake that leaves the intent keeps it parked; the budget bounds it (200 ms); a full cap answers at once; NOT_PRIMARY after a wake and after a timeout; a member stop ends it; the receipt cases; source order (park before the ReadIndex and before staging; RESOLVE and DROP apply wake). Mutants, each killed by that test (intel2, amd): wake removed (`EFS_PARK_NO_WAKE`), budget ignored (`EFS_PARK_IGNORE_BUDGET`), cap removed (`EFS_PARK_NO_CAP`), re-check after the wake removed (`EFS_PARK_NO_RECHECK`), busy check moved after staging (`EFS_PARK_AFTER_STAGE`).

**Measurement** (intel1, 8 cores, 5 alternating pairs; the 1-minute load at each start is in the table, all below 2; `park_measure.sh`, `park_summarize.py`; part b of `utimens_cost.py`: 200 utimensat calls beside the writer, the writer alone for the same wall time; `stall` is the 8 s window of `tests/test_k128_writer_stall.py` at 8 lanes):

| lanes | arm | writer fraction per run (median) | BUSY per 1,000 REPORTs per run | parks per 1,000 REPORTs | park p50 ms (per run) | utimensat p50 ms | caller errors |
|---|---|---|---|---|---|---|---|
| 8 | base | 0.02, 0.25, 0.31, 0.01, 0.01 (0.02) | 455, 97, 67, 714, 714 | 0 | - | 11.3 to 12.1 | 0 of 1,000 |
| 8 | park | 0.11, 0.08, 0.12, 0.10, 0.64 (0.11) | 55, 0, 0, 22, 20 | 236, 353, 154, 178, 83 | 139, 146, 378, 337, 2.7 | 11.3 to 12.5 | 0 of 1,000 |
| 64 | base | 0.05, 0.13, 0.08, 0.10, 0.04 (0.08) | 209, 157, 216, 258, 353 | 0 | - | 17.5 to 18.3 | 0 of 1,000 |
| 64 | park | 0.03, 0.02, 0.02, 0.03, 0.56 (0.03) | 0, 0, 0, 0, 20 | 200, 500, 500, 318, 137 | 2194, 1111, 594, 549, 4.9 | 17.4 to 19.5 | 0 of 1,000 |

`stall` fraction (8 lanes, 8 s window): base 0.14, 0.20, 0.24, 0.25, 0.12; park 0.10, 0.74, 0.14, 0.69, 0.18. **`stall` holds above 0.5 in 2 of 5 park runs and in none of the base runs, so it does not hold in every run; not wired.** Plain write path (writer alone, no utimens, ops/s per run): 8 lanes base 83, 84, 82, 81, 81 and park 85, 82, 81, 82, 83; 64 lanes base 84, 83, 82, 82, 84 and park 82, 83, 82, 83, 82. **Not below the base** (medians 82 and 82, 83 and 82). Park duration p95 and max reached the whole budget (about 8,000 ms) in 8 of the 10 utimens runs.

**Reading.** Since removing the BUSY answers did not raise the writer's rate, the client's pause was not the cause of the stall; where the writer's time goes is the next measurement. The park removes the BUSY answers (base 67 to 714 per 1,000 REPORTs at 8 lanes, park 0 to 55) and the utimensat latency is unchanged, but the writer's rate does not improve: its medians are 0.11 against 0.02 at 8 lanes and 0.03 against 0.08 at 64 lanes, and `stall` is 0.18 against 0.20 in the median. Two reasons. (a) With a continuous loop an intent stands about nine of every eleven milliseconds, so a woken REPORT finds the next utimens already holding the inode again and parks again (the fallback BUSY, condition 6, fired 0 to 55 times per 1,000 REPORTs; the park p50 of 139 to 2,194 ms is the writer waiting for a gap). (b) **One park per run lasted the whole budget although no utimens was running** (one in each of runs 1 to 4 at both lane counts). A trace build (`park_trace_patch.py`, iterations and wake counts) on intel1 caught it three times: the last wake before it came within 15 ms of the start (16 wakes, the intent still standing at each), then nothing for 7.9 s, and the intent was gone when the timed wait expired (`still=0`, `wakes=16`). Raw excerpt: `longpark/n3-excerpt.log`. The intent was therefore removed by something that did not reach `host_park_wake`, or a RESOLVE did not apply for 7.9 s; I could not tell which in this round (RESOLVE and DROP are the only intent deleters in `txn.c`; DROP now wakes too and the long parks stayed). **This is an open finding, and the no-lost-wake property is established by the unit test of the primitives, not by this live run.** The base shows the same standing intent as BUSY answers until a recovery clears it (its writer fraction is 0.01 to 0.02 in three of five 8-lane runs).

**Stop conditions** (none hit): the park holds no lock other than its own mutex; the handler pool is capped without a new thread (the connection thread parks); the write path without utimens is not slower.

## Writer stall, where the time goes

**MEASURED (Nov 13, intel2, measurement only, no fix).** Question: beside a continuous utimens loop, where does the
writer's time go, per operation (pwrite 128 KiB + fsync), per stage?

Source: `54dc2fefb` (head of this branch, no park) plus `scripts/evidence/k128/stage_trace_patch.py` on a copy; the patch
adds one trace line per stage to `src/client/write.c`, `src/client/inode_rpc.c` and `src/server/raft_host.c` (CLOCK_MONOTONIC
start, end, thread, name; printed when the function returns). Build: `make -j8` and `make -j8 tests/faults/efsd` in the copy
(gcc -O3, `EFS_BUILD_ID` unknown, traced). Environment: intel2, load average 5.5 to 6.9 during the runs (shared with a review and
Task HC; a timeline of stages matters here, not absolute rates), three loopback daemons (TCP), leaders on node 3, mount 2
the writer, mount 1 the utimens loop, buffered I/O through FUSE, the 8-lane file of the gate (4096 bytes into each of chunks
0 to 7, then 128 KiB pwrite + fsync cycling over those chunks), 1 GiB quota. Three runs, each a fresh cluster and three arms of
10 s: the writer alone, the writer with a continuous utimens loop on the other mount, the writer alone again (the second alone
arm shows no drift). Command, from the copy: `python3 scripts/evidence/k128/stage_timeline.py --runs 3 --window 10 --out DIR`
(TMPDIR on the host). Each stage's trace lines are clipped to the writer's operation windows; the table is the summed time in
the stage as a share of the writer's operation wall time (inclusive: stages nest and run on several threads). A server stage
counts only inside a REPORT handler (`s_report`, same thread). Not measured: the time inside the kernel and FUSE
(pwrite and fsync are measured at the Python call), and the standing time of the utimens intent on the server.

Operations in 10 s (the three runs): alone 908, 820, 786 (second alone 818, 767, 858); with the loop 192, 205, 298, and no
operation failed. The loop completed 697, 654, 589 utimensat calls (p50 11.5 to 12.1 ms, max 836, 399, 403 ms, no error).
Slowest writer operation with the loop: 5,547 ms, 3,133 ms, 1,531 ms (alone 35 to 37 ms; 85 ms once in the second alone arm).

Share of the writer's operation wall time, median of the three runs (range in brackets for the loop arm):

| stage | writer alone | writer with utimens loop |
|---|---|---|
| fsync call (of the op; the pwrite is 1.6 % alone, 0.4 % with) | 98.4 % | 99.6 % |
| client flush, `dcache_flush_ino` | 1.0 % | 0.2 % |
| PUT, `put_pool_run` (fragment upload, `put_fragments` 11 % alone, 3 % with) | 28.4 % | 8.6 % (6.8 to 13.6) |
| REPORT cycle, `report_dirty_ino` (the whole publication of the fsync) | 18.9 % | 78.2 % (66.2 to 81.1) |
| of it: pause after a BUSY answer (`pause`) | 0 | **71.1 % (56.0 to 75.0)** |
| of it: send to reply, all attempts (`recv`) | 17.8 % | 6.8 % (5.9 to 9.8) |
| server, REPORT handler (`s_report`) | 16.8 % | 6.5 % (5.7 to 9.3) |
| server: ReadIndex / session admit / PROPOSE / apply wait inside it | 1.6 / 0.0 / 0.2 / 2.2 % | 0.5 / 0.0 / 0.1 / 1.5 % |
| client waits: table lock, publication slot (`pub_cv`), PUT queue, unit idle, report admit, connection checkout | 0.0 % each | 0.0 % each |
| in no traced stage (kernel, FUSE, thread hand-off) | about 53 % | about 13 % |

Findings, all from the table and the per-operation timelines (`run*.with_utimens.slowest.txt`, one line per stage of the
slowest operation of each arm):

- **With the loop the writer's time is the client's pause after a BUSY answer: 56 to 75 % of its wall time.** The server
  is not where the time goes: the REPORT handler is 6 to 9 % of it, ReadIndex and the apply wait about 2 %, and there is
  no wait on a lock or slot on the client (0.0 % in every run). The PUT and the client flush get *cheaper* in the share
  because the operations are far fewer.
- The BUSY answers are few and come in streaks. Per run 25, 35 and 35 pauses against 409 to 631 REPORT attempts (two per
  call: the first reaches a node that answers NOT_PRIMARY with the owner), so about 12 % of REPORT calls got a BUSY. In
  the slowest operation of each run **every attempt was BUSY until the last** (9, 6 and 4 pauses: 100, 200, 400, then
  800 ms each, 5,540 ms in the worst, the sum of the pauses), and the answer that ended it was OK on the next attempt. The
  server's reply to each attempt was immediate (`s_report` 4 to 5 ms, verdict -13 = BUSY from the PUBLISH batch's
  apply): the REPORT does not wait for the inode key on the server, the apply answers at once, so the pause is the whole cost.
- That a streak runs 4 to 9 attempts while the average BUSY rate is 12 % says that the intent does not stand at random: it
  stood at each of 9 attempts spread over 5.5 s while the loop ran. This table cannot say whether the intent
  stands that often (each utimens keeps its intents across its PREPARE, DECIDE and RESOLVE entries, about 12 ms per call at
  one call after another) or whether a leftover intent stands until the recovery scan; the server side of the utimens
  transaction was traced only as `s_batch_flush` and `s_propose_wait`, not as the time an intent stands.
- Consistent with the park round (above): a park removes the BUSY answers but the writer is no faster, and the pause
  here is the only stage that grows with the loop, so the time a REPORT has to wait for the intent is what is lost, not the
  pause as such; the park waited for the same intent. The unexplained whole-budget park there could be such a streak; this table does not show it.
- Not done (no fix until the coordinator has seen this): measure the time the utimens intent stands on the server
  (PREPARE apply to RESOLVE apply) and the gap between two utimens calls, to see whether the writer's attempts at 100 to
  800 ms intervals can find the intent absent at all.

Raw output (trace lines of the writer mount, the per-run JSON, the slowest-operation timelines) is outside Git on intel2,
`~maik/efs-artifacts/taskGA-20261113-k128-stages/measure/` (SHA256SUMS there). The load average was not controlled.

## Reproduction

Build the branch on a Linux host with FUSE (`make -j && make -j tests/faults/efsd`); `TMPDIR=<dir> python3 scripts/evidence/k121/utimens_cost.py --lanes 1,8,32,64 --b-lanes 8,64 --calls 200 --out DIR` in the tree under test, alternating trees and 5 runs each; `python3 scripts/evidence/k128/summarize.py DIR`; `python3 tests/test_k128_utimens_writer.py`; `python3 tests/test_mtime_prepare_batch.py`; `sh scripts/evidence/k128/mutants.sh <tree> <outdir> 3`. Cleanup: the scripts stop their daemons and mounts; delete work directories with `edelete --force --delete`.

**Park round reproduction (on the side branch `claude/task-ga-k128-park`).** On a Linux host with FUSE and load below 2: build two trees (the park tree and the base, `git archive <commit> | tar -x -C <dir>`; `make -j8 && make -j8 tests/faults/efsd` in each), patch each with `python3 scripts/evidence/k128/park_trace_patch.py <tree>` (the base with the extra argument `base`), then `TMPDIR=<dir> bash scripts/evidence/k128/park_measure.sh <base-tree> <park-tree> <outdir> 5` and `python3 scripts/evidence/k128/park_summarize.py <outdir>` (both under `scripts/evidence/k128/`). Prerequisites: three loopback daemons and two FUSE mounts (`tests/k33_daemons.py`); the workload is 200 utimensat calls beside a writer (128 KiB pwrite plus fsync in a loop) at 8 and 64 lanes, the same writer alone for the same wall time, and the `stall` window; cleanup: `edelete` the `TMPDIR` work directories (`K128_KEEP=1` keeps them). The long-park trace: the same patch with the iteration lines, `K128_KEEP=1 python3 scripts/evidence/k121/utimens_cost.py --lanes 8 --b-lanes 8 --calls 200 --no-c`, then `grep 'park_us=[0-9]\{7,\}'` in the node logs.

## Verification (intel2)

First round on the tree at `bc34b2785` (before the gate window became time-based; `verify/summary.txt`): `make -j` 0, `make test-bins` 0, `make -j tests/faults/efsd` 0, `make test` 0, `python3 tests/test_make_test_recipe.py` 0, the gate five times 0, 0, 0, **1**, 0 (run 4: the writer made 1 operation in the 2.4 s window, one 2.3 s client pause: the fraction check was a flake, so the window was made 8 s), `tests/test_mtime_prepare_batch.py` 0, `./tests/test_txn` 0, `./tests/test_meta_apply` 0, `scripts/tests_for.py server/raft_host --run` 0, `scripts/tests_for.py meta/txn --run` 0, `tests/sanitizer_check.sh asan` 0, `tests/sanitizer_check.sh tsan` 0.
Second round on the final tree `a09716c47` (`verify/summary2.txt`): `make -j` 0, `make -j tests/faults/efsd` 0, `python3 tests/test_make_test_recipe.py` 0, the gate five times: 0, 0, 0, 0, 0. The change between the rounds is only the gate test, its budget row and this page; the other commands were not repeated on `a09716c47` (nothing they test changed). Mac: `python3 scripts/gen_ledger.py --write`, `sh scripts/rebuild-code-graph.sh`, `python3 tests/test_code_graph.py`, `python3 docs/gen-architecture-full.py`, `make docs-check` at commit time; exit codes in the report.

## Raw output and what was not verified

Raw output on intel2: `~/efs-artifacts/taskGA-20261113-k128/` (`step1/`, `step2/`, `step5/`, `mutants/`, `verify/`), not committed; `SHA256SUMS` there, its own sha256 is `824ae48e3dd3296ab4b077cf2eb650af2210fb34f6d49a9975d4831f92464fc0`. Not verified: a cluster with more than three members; a file with 32 or more lanes beside a writer (only 8 and 64 measured); the intents-and-rows equivalence of the batch is argued from the commands and the existing transaction tests, not compared row by row; the client's 50 ms pause per BUSY (not changed).
