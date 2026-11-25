# K134 on devel with K165: the utimens loop sleeps, the writer runs (measurement and proposal, Nov 24 2026)

Verdict: **measured on devel `49b09516c`; the picture of the row has reversed, and the cause of the sleep is a STALE that the handler maps to BUSY.** Proposal below, measured in a scratch tree; no fix in the repository (`src/server/raft_host.c` is in R2's wave). Purpose: K134's owed step "measure first on devel with K165, then propose".

## Result

1. **Beside a continuous `utimensat` loop the writer runs at 0.82 to 0.89 of its alone rate; the utimens loop runs at 0.17 to 0.22 of its own.** The row's starvation (writer at 0.00 to 0.35, 71 % of its time in the REPORT pause) is gone on devel: the writer's REPORT answers BUSY only 3 to 5 times in 8 s (300 to 500 ms of sleep). The sleeping moved to the other side: **the utimens loop spends 5.7 to 6.2 s of its 8 s in client pauses (71 to 77 %)**, 92 to 105 pauses of about 56 ms, one call in nine.
2. **The ladder is a STALE, not a BUSY.** Every refusal of a utimens at the handler (94 to 105 per run, 295 of 295 in 3 runs) is a STALE from the lane PREPARE (a lane's publication moved after the capture) that `host_regular_mtime` maps to BUSY (`src/server/raft_host.c:21509`, the K128 mapping); there was no native BUSY. The client sees BUSY (status 5) and sleeps `50 ms << attempt` (`rpc_writer_retry_pause`, `src/client/inode_rpc.c:2224`); no STALE ever reaches the client's ladder (status 11: 0 sleeps).
3. **A second look at the handler finds nothing to wait for.** When the handler checks, after the refusal, whether an exclusive intent still stands on the inode row or its lanes (`efs_report_blocked`), none does in 295 of 295 cases: the cause is over before the 50 ms sleep starts. One immediate rerun of the whole attempt (re-capture and PREPARE again) in the handler, with no sleep and no wait, brings the utimens loop to 0.70 to 0.77 and costs the writer 0.48 to 0.56 (5 runs), and the K128 gate passes 3 of 3 (below).
4. **Proposal:** in `host_regular_mtime`, rerun the attempt once at once when it ended STALE (the capture moved), as K165 did for REPORT. No sleep, no new bound, no change to what the client sees except fewer BUSY answers.

## What was run

- Host node9900 (192 cores, load 1.7 to 7.5), tree devel `49b09516c` plus the log lines of `scripts/evidence/k134/ladder_patch.py`, 3 loopback members (`tests/k33_daemons.py`, TCP, `tests/faults/efsd`), buffered FUSE, two mounts; writer on mount 2 (128 KiB pwrite + fsync, 8 lanes), utimens loop on mount 1. `EFS_FUSE_PREFIX=/data1/efs/deps/libfuse`, `TMPDIR=/tmp/efs-r2-tmp`. Raw: `~/efs-artifacts/r2-20261124/{k134n,rates,k134fix,k134fix2,k134fix3,k134src}` (run on node9900) and `.../k134` (run on fstor007 at load 20, another session's gates); the ORCD home directory is shared by both hosts; `SHA256SUMS` in each directory; not committed.
- Reproduction: `python3 tests/test_k128_writer_stall.py` (8 s window; writer fraction printed) and `python3 scripts/evidence/k134/rates.py` (three phases of 8 s: writer alone, utimens loop alone, both; prints `K134R {json}`; `K134_KEEP=1` keeps the logs). Pause summary: `python3 scripts/evidence/k134/ladder_summary.py MOUNT_LOG...`. Scratch experiment: `python3 scripts/evidence/k134/experiment_patch.py TREE`. Cleanup: the scripts delete their work directories.

## Where the time goes (5 runs of `tests/test_k128_writer_stall.py`, node9900, load 3.7 to 5.9)

| run | writer alone ops/s | utimens calls in 8 s | writer beside / alone | utimens pauses (type 63, BUSY): count, ms slept in all, highest attempt | writer REPORT pauses (type 67, BUSY): count, ms |
|---|---|---|---|---|---|
| 1 | 577 | 1,023 | 0.83 | 101, 5,656, 2 | 4, 400 |
| 2 | 574 | 921 | 0.87 | 92, 5,706, 3 | 0 |
| 3 | 577 | 892 | 0.84 | 103, 6,156, 2 | 5, 500 |
| 4 | 617 | 1,126 | 0.79 | 105, 5,656, 1 | 5, 500 |
| 5 | 300 | 939 | 1.50 (the alone phase was slow) | 100, 5,806, 2 | 3, 300 |

The writer's longest operation is 105 to 107 ms (the first REPORT pause of 100 ms) in about half of the runs and 5 to 27 ms in the others. First set, fstor007 at load 20 to 22 (3 runs): fractions 0.77, 0.79, 0.94, utimens pauses 89, 95, 104 (5.4 to 6.2 s), writer pauses 6, 4, 0: the same shape.

## Both sides against their own alone rates (`rates.py`, node9900, load 4.2 to 4.9, 3 runs)

| run | writer alone | utimens alone | writer both | utimens both | writer fraction | utimens fraction | writer longest ms |
|---|---|---|---|---|---|---|---|
| 1 | 578/s | 579/s | 474/s | 128/s | 0.82 | 0.22 | 110 |
| 2 | 577/s | 507/s | 491/s | 97/s | 0.85 | 0.19 | 7 |
| 3 | 576/s | 514/s | 510/s | 85/s | 0.89 | 0.17 | 57 |

The K134 invariant (both make progress in proportion) does not hold: the utimens loop gets about a fifth of its rate while the writer keeps about nine tenths.

## Why the sleep is not needed (server refusal sources, `k134src`, 3 runs, load 1.7 to 3.2)

`ladder_patch.py` also logs what the handler refused with before the K128 mapping: STALE mapped to BUSY 105, 96, 94 times; native BUSY 0, 0, 0. A STALE here means "a lane's publication moved after the capture"; the remedy is a new capture, which is what the client's retry does after its 50 ms sleep. The writer publishes about every 1.7 ms, so the state the second capture meets is current and the lane is free: in the instrumented variant (`k134fix2`, 3 runs) the handler looked for a standing intent after each refusal and found none in 98, 102 and 95 of 98, 102 and 95 cases.

## Experiment (scratch tree, not in the repository)

`experiment_patch.py` makes `host_regular_mtime` rerun its attempt once at once after a refusal when no intent can be seen (and wait for the next apply of the holding group, bounded by one read grant, when one can; that branch never ran). Node9900, load 3.3 to 5.1:

| variant | writer fraction | utimens fraction | notes |
|---|---|---|---|
| devel (above) | 0.82, 0.85, 0.89 | 0.22, 0.19, 0.17 | `rates.py` |
| wait only, no rerun (`k134fix`) | 0.56, 0.82, 0.91 | 0.39, 0.20, 0.16 | the wait never applied; run 1 was luck |
| one immediate rerun (`k134fix3`, 5 runs) | 0.51, 0.50, 0.56, 0.48, 0.53 | 0.71, 0.73, 0.77, 0.70, 0.77 | writer longest 8 to 106 ms |

`tests/test_k128_utimens_writer.py` (the K128 gate) with one rerun, 3 runs: PASS 3 of 3 (every utimens 0, no writer error, readback exact), utimens calls in 8 s 3,488, 3,464 and 3,271 (devel: 892 to 1,126), writer fraction 0.56, 0.52, 0.56. With the wait-only variant the gate also passed (0.91, 0.90, 0.83; 850, 761, 957 calls).

## Proposal (nothing applied in the repository)

In `host_regular_mtime` (`raft_host.c:21569` now), when the attempt ends STALE (before the K128 mapping to BUSY), run the attempt again at once, as the REPORT handler runs its identical request again after its wait (K165). Measured: one rerun. Not measured: a loop bounded by the existing read grant (`HOST_READ_TRIES x HOST_TICK_US`) instead of one rerun; with one rerun the remaining refusals (a second STALE) still go to the client's ladder as today, so the worst case is unchanged. No sleep is added, no bound is raised, and a refusal that is not STALE (a native BUSY: 0 in the runs) is passed through. The change moves cost to the writer (0.82 to 0.89 becomes 0.48 to 0.56), which is what a fair split of one file between two clients looks like; if the writer's share must stay higher, the order in which the two retries meet is the next lever, not a sleep.
   Test to add with it: a stub-level test that a STALE from the lane PREPARE reruns exactly once and a second STALE maps to BUSY, plus the K128 gate; mutants: no rerun, rerun twice.

## Limitations

- One host (node9900) for the numbers that matter; the fstor007 set ran at load 20 and is the same in shape only. Three runs per variant (five for the rerun), no confidence interval.
- The rerun count that was BUSY again was not logged (the fractions say it is small); the K128 gate and `rates.py` do not cover other intent-taking calls (chmod, truncate, rename).
- "Both sides in proportion" has no agreed target: 0.5 / 0.74 is balanced, not proven fair.
- The experiment ran the K128 gate only; not the K121, K131 or posix suites, TSan or ASan.

## Fix as built (unit test; host numbers not yet taken)

`host_regular_mtime` (`src/server/raft_host.c`) is now a wrapper around `host_regular_mtime_once` (the old body, returning the raw status): a STALE reruns the attempt once at once, and a second STALE maps to BUSY as before (K128). No sleep, no new bound. The wait branch of the experiment is **dropped**: it never ran in 295 refusals (no intent stood after the refusal), so no test can make it run and it would be dead code.
Test: `tests/test_k134_mtime_rerun.py` compiles the real wrapper around a stub attempt: STALE then OK answers OK in exactly two attempts (no BUSY to the client); two STALEs answer BUSY in exactly two attempts; OK, BUSY and IO are one attempt; mutants no rerun, rerun until OK and no BUSY mapping are killed.
Open for the host run: both sides after the fix beside their alone rates (the experiment: utimens 0.70 to 0.77, writer 0.48 to 0.56), and the statement whether the writer dropping from about 0.85 to about 0.5 is the proportional sharing K134 asks for.

**What the code guarantees (comment reworded).** The wrapper reruns on every STALE, not only when no intent is visible (the measured variant checked first). A STALE can come from a lane PREPARE (measured: 295 of 295), the inode-row, owner or receipt PREPARE; each attempt starts from nothing (new capture and txid, the same opid, no double apply), and a standing receipt intent answers BUSY (`append_plan.c:125`), so the rerun cannot make a refusal worse.
**Cost, stated plainly.** About 3.5 times more utimens commits per second (3,271 to 3,488 calls in 8 s against 892 to 1,126) means more windows in which the writer's REPORT meets an intent and waits; nothing guarantees a fair share, both sides are bounded (the writer's REPORT wait by `HOST_READ_TRIES x HOST_TICK_US`, the utimens by one rerun and then the client's ladder).

## Both sides after the fix (node9900, Nov 25 2026, `rates.py`, 3 runs each, timed host, load 1.0 to 3.0)

Verdict: **PASS for the fix's purpose (the utimens loop no longer sleeps); the split is a rebalance, not a guarantee.** Before: devel `ec999268e` (the sleep on every STALE); after: merged `7d6f2a5c4`.

| run | writer alone | utimens alone | writer both (frac) | utimens both (frac) | writer longest ms |
|---|---|---|---|---|---|
| devel 1 | 581/s | 569/s | 503/s (0.87) | 110/s (0.19) | 105 |
| devel 2 | 572/s | 548/s | 468/s (0.82) | 116/s (0.21) | 106 |
| devel 3 | 568/s | 488/s | 473/s (0.83) | 109/s (0.22) | 105 |
| fixed 1 | 571/s | 531/s | 306/s (0.53) | 387/s (0.73) | 106 |
| fixed 2 | 589/s | 543/s | 281/s (0.48) | 387/s (0.71) | 106 |
| fixed 3 | 564/s | 532/s | 271/s (0.48) | 384/s (0.72) | 106 |

**Is the writer's drop from about 0.85 to about 0.5 the proportional sharing K134 asks for?** It is a rebalance toward it, not proof of it. Before, the writer kept 0.82 to 0.87 and the utimens loop 0.19 to 0.22 (the two fractions sum to 1.04 to 1.06: the utimens loop was the one starved, sleeping 71 to 77 % of its time). After, 0.48 to 0.53 and 0.71 to 0.73 (sum 1.20 to 1.26: more work done in all, neither side starved, every call completes, the writer has no errors). The writer's longest operation stays 105 to 106 ms (one REPORT pause) in all six runs. Nothing in the code gives each side a guaranteed share: the split is whatever the two retries do when they meet, so it is not a new imbalance but also not a fairness mechanism; both sides are bounded (the writer's REPORT wait by `HOST_READ_TRIES x HOST_TICK_US`, the utimens by the one rerun and then the client's ladder). The K128 gate (`tests/test_k128_utimens_writer.py`) and the K128 stall test pass on the fixed tree on fstor007 (reproducer set, rc 0).

Reproduction: `python3 scripts/evidence/k134/rates.py` in each tree (copy it into the devel tree). Raw: `~/efs-artifacts/r2-20261125-timed` on the ORCD shared home (`k134-m-run*`, `k134b-d-run*`; the first `k134-d-run*` files are a failed start, the script was not in the devel tree). Limitations: one host, three runs per side, the devel runs and the fixed runs were not interleaved (devel last), no interval, `make test` etc. in the table of the K167 page.
