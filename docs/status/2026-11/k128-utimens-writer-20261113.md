# K128 utimens on a file under write: EIO for the caller and a stalled writer (2026-11-13)

## Current state

**Fixed on the branch `claude/task-ga-k121-b357d3` (head: see the ledger entry), verified on intel2; no K row or status README touched.** K128 reproduced on devel `6290ca516` in 3 of 3 runs (the caller got EIO on 7 to 53 of 200 `utimensat` calls at 8 and 64 lanes; the writer on the other mount fell to 0 to 12 % of its alone count, its longest call 1.5 to 16 s). Both causes were confirmed by one observation each (below). Two changes in `src/server/raft_host.c`: a STALE of a regular-file utimens leaves as BUSY (the client's existing BUSY retry inside the caller's deadline takes it from there), and the images of one utimens are batched per Raft group and waited for once (`host_mtime_prepare`, `host_mtime_decide`, `host_mtime_resolve`). Result on the branch: **0 caller errors in 1,000 calls** (5 runs, 8 and 64 lanes), `utimensat` p50 11.2 ms at 8 lanes and 17.3 ms at 64 lanes (devel 23.9 and 129.5 ms), **6 Raft entries per call at any lane count** (devel 14.0 at 8 lanes, 70.2 at 64).

**Not fixed, a stop condition of the task: the writer beside a continuous utimens loop is still slow.** It completed 0.04 to 0.48 of its alone count at 8 lanes and 0.08 to 0.15 at 64 lanes (below half in 9 of 10 runs; devel 0.00 to 0.12). The remaining cost is the client's pause of `50 ms << min(attempt, 4)` per BUSY answer of a REPORT (`rpc_writer_retry_pause`, `src/client/inode_rpc.c`); the loop re-takes an intent every 11 to 17 ms, so a REPORT meets one often. Changing that pause is the coordinator's ruling, not made here.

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

- `host_regular_mtime`: `return rc == EFS_ERR_STALE ? EFS_ERR_BUSY : rc`, after the partly prepared transaction was aborted as before (`efs_meta_execute_mtime` decides ABORT and resolves on the first refused PREPARE). The client's BUSY retry (`rpc_send_recv_shard`, same attempt and deadline bounds as any BUSY) re-runs the whole call from a new capture; **at the caller's deadline the call returns EFS_ERR_BUSY, which the mount maps to `EBUSY`**, with a `retry-stop ... reason=deadline` line on stderr. No new retry loop on the server.
- Batching: `struct host_mtime_ctx` holds the images in a `host_txn_batch` (one TXN_BATCH entry per Raft group, a lone command unbatched). `host_mtime_decide` flushes at COMMIT, waits for every ref once (`host_wait_refs`), and turns a COMMIT whose PREPAREs did not all apply (a refused member, a failed proposal, a failed wait) into ABORT + RESOLVE, as `host_append_reserve_decide` does; ABORT proposes nothing buffered. `host_regular_mtime` drops the batch on every exit. The session owner row is prepared as one of the batched images, as an exclusive value, unchanged (not the K132 guard kind, not touched). Unlike the append reserve nothing is prepared synchronously first: any order of the compares is equivalent because each PREPARE is an exact-image compare and a failure aborts all.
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

## Reproduction

Build the branch on a Linux host with FUSE (`make -j && make -j tests/faults/efsd`); `TMPDIR=<dir> python3 scripts/evidence/k121/utimens_cost.py --lanes 1,8,32,64 --b-lanes 8,64 --calls 200 --out DIR` in the tree under test, alternating trees and 5 runs each; `python3 scripts/evidence/k128/summarize.py DIR`; `python3 tests/test_k128_utimens_writer.py`; `python3 tests/test_mtime_prepare_batch.py`; `sh scripts/evidence/k128/mutants.sh <tree> <outdir> 3`. Cleanup: the scripts stop their daemons and mounts; delete work directories with `edelete --force --delete`.

## Verification (intel2)

First round on the tree at `bc34b2785` (before the gate window became time-based; `verify/summary.txt`): `make -j` 0, `make test-bins` 0, `make -j tests/faults/efsd` 0, `make test` 0, `python3 tests/test_make_test_recipe.py` 0, the gate five times 0, 0, 0, **1**, 0 (run 4: the writer made 1 operation in the 2.4 s window, one 2.3 s client pause: the fraction check was a flake, so the window was made 8 s), `tests/test_mtime_prepare_batch.py` 0, `./tests/test_txn` 0, `./tests/test_meta_apply` 0, `scripts/tests_for.py server/raft_host --run` 0, `scripts/tests_for.py meta/txn --run` 0, `tests/sanitizer_check.sh asan` 0, `tests/sanitizer_check.sh tsan` 0.
Second round on the final tree `a09716c47` (`verify/summary2.txt`): `make -j` 0, `make -j tests/faults/efsd` 0, `python3 tests/test_make_test_recipe.py` 0, the gate five times: 0, 0, 0, 0, 0. The change between the rounds is only the gate test, its budget row and this page; the other commands were not repeated on `a09716c47` (nothing they test changed). Mac: `python3 scripts/gen_ledger.py --write`, `sh scripts/rebuild-code-graph.sh`, `python3 tests/test_code_graph.py`, `python3 docs/gen-architecture-full.py`, `make docs-check` at commit time; exit codes in the report.

## Raw output and what was not verified

Raw output on intel2: `~/efs-artifacts/taskGA-20261113-k128/` (`step1/`, `step2/`, `step5/`, `mutants/`, `verify/`), not committed; `SHA256SUMS` there, its own sha256 is `824ae48e3dd3296ab4b077cf2eb650af2210fb34f6d49a9975d4831f92464fc0`. Not verified: a cluster with more than three members; a file with 32 or more lanes beside a writer (only 8 and 64 measured); the intents-and-rows equivalence of the batch is argued from the commands and the existing transaction tests, not compared row by row; the client's 50 ms pause per BUSY (not changed).
