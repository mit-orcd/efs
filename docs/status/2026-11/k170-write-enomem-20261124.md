# K170: a write under cache pressure fails with ENOMEM instead of waiting

State on devel `0fc2c0748` (2026-11-27): **OPEN, FAIL: a flush that `write()` runs itself still fails at once, with `ENOMEM`** (unit probe) or `EIO` (from reading); see
[State on devel](#state-on-devel-0fc2c0748-2026-11-27). K171 as of `176d6b2c7` does not change this:
[K171 and the open paths](#k171-and-the-open-paths-2026-11-27). A fix is on a branch, not merged:
[Fix for the open paths](#fix-for-the-open-paths-2026-11-27), with its
[Linux and mounted runs](#open-path-fix-linux-and-mounted-runs-2026-11-28).

2026-11-28, the branch on devel `af91becf4` and after its static review:
[On devel af91becf4](#on-devel-af91becf4-2026-11-28), [Review of b8bf53488](#review-of-b8bf53488-truncate-no-sleeps-sanitizer-lists-2026-11-28).

2026-11-28, **FAIL, stored data, devel too**: an `O_APPEND` `write()` answered `EIO` by a late reservation leaves NUL bytes in the
file: [Late append reservation](#late-append-reservation-what-the-file-holds-2026-11-28).

ior comparison on devel `5360d98ee` (2026-11-27): **NOTRUN, not a reproducer** (the control failed in 2 of 48, under the 3 fixed in
advance); see [the run](#ior-comparison-on-node9900-design-fixed-2026-11-27). The verdict below is the earlier branch rounds'.

Verdict: **NOTRUN for the round after `ab5a58865` (small-budget reserve, self-wake classification, error precedence, TSan entry): coded, host runs pending; the numbers below are for `ab5a58865`. At `ab5a58865`: PASS on node9900 and fstor007 for the final head (unit test, 13 of 13 mutants, `make test`, TSan, ASan, K153 mutants; five quiet
32-task pairs: devel failed 1 of 5 with `write() ENOMEM`, the fix 0 of 5, throughput within the spread). The cause rests on a trace at 32 tasks and on the unit test, not on a log of the failing 16-task run: the
`stage=buffer` line P1 saw is consistent with it, not proof. Devel failed 1 of 8 at 16 tasks and 2 of 4 at 32 (node9900 1 of 3, fstor007
1 of 1); the fixed tree failed 0 of 7 and 0 of 5.** Row:
[K170](../k/K170.md). Related: [K153](../k/K153.md) (the pressure wait).

## Cause

Not a reserve error. Every `efs_buf_reserve_request` error other than BUSY is a real allocation failure: the credit key,
the `calloc` of the thread's credit owner and `pthread_setspecific` (`src/client/bufpool.c`, `efs_buf_reserve_request`).
None of them was reached: a traced run (below) printed no line for any `return -ENOMEM` site of
`fuse_write_admit_run` that follows a reserve.

The ENOMEM comes from the drain itself. A writer that finds the cache full reclaims by flushing a dirty file
(`fuse_pressure_flush`, `src/client/efs_fuse/append.c`). The flush snapshots each dirty chunk into a copy with
`efs_buf_alloc` (`dcache_steal_dirty`, `src/client/write.c:7121`; the copy is freed by the flushing thread right after its
PUT, `dcache_flush_complete` `:7322`; the local body it leaves behind stays until REPORT, `dcache_note_committed`). A draining thread may
spend the drain headroom above the hard limit (`src/client/bufpool.c` `buf_alloc`, `t_drain ? g_hard + g_drain` in `limit`, refused at the
`goto out` that follows). With 16 writers draining at once, each cohort of up to `EFS_WRITE_PIPELINE` (32) chunks, the headroom is gone
(`live == hard + drain` exactly, 320 MiB of the 384 MiB total on these runs), `efs_buf_alloc` returns NULL, the flush returns
`EFS_ERR_NOMEM`, and `fuse_write_admit_run` maps it to `-ENOMEM` at once (`src/client/efs_fuse/write.c:147-150` on
devel). It is no storage error and no real malloc failure: other drains hold the scratch and give it back as their PUTs finish,
within milliseconds.

Why P1's log showed it 0.39 s after the first `dcache-pressure` line with 29.6 s of deadline left and no
`write-pressure-exhausted` line: the failing path returns before the wait loop, and the pressure line is printed on
every pass that finds the cache full. A second defect makes the failure worse: `pressure_flush_locked` skipped the REPORT
when the PUT pass failed, so a cohort cut after 16 PUTs kept the 16 committed bodies (freed at REPORT) until some other
flush of that file ran.

A third one appeared when the wait existed: a cohort steals up to 32 copies before its PUTs run, and each PUT takes a parity
fragment (`dcache_put_now_budgeted`, `src/client/write.c:5132`, pool worker, drain headroom; 64 KiB of data, charged a whole 128 KiB chunk
by `buf_charge`). Copies that took all the
headroom starve their own parity: every PUT fails with NOMEM, nothing is published, and the writer retries until the deadline
(the unit test `partial` showed 485 passes in 3 s). The copies now leave a reserve (below).

## Trace evidence (a temporary log line on a host copy, not committed)

A copy of devel `d8c094684` with a log line at each ENOMEM site and at each refused `buf_alloc`, built on fstor007
(`EFS_GIT_ID=k170trace`), 3 members, TCP, 2 MiB transfers, 512 MiB per task:

| Tasks | Result | Evidence |
| --- | --- | --- |
| 16 | passed (150 MiB/s easy write) | 5681 `dcache-pressure` lines, no `write-admission-fail` |
| 32 | `write()` ENOMEM | 6 `write-admission-fail` lines, all at `site=flush rc=-2` (none at a reserve site); the refused allocations printed `spec=0 t_drain=1 or 2 credit=0 live=335544320 limit=335544320 hard=268435456 drain=67108864` |

## The fix

- `src/client/bufpool.c`: `buf_alloc` counts the demand allocations the budget refused (`efs_buf_alloc_refusals`), as opposed
  to a malloc failure or a speculative (prefetch) refusal. A waiter that asked for scratch
  (`efs_buf_pressure_scratch`) is woken when one more copy fits under hard plus drain (`scratch_room_locked`), by the same
  capacity wake that serves a request waiter; a copy freed before the registration is found under the pool lock.
- `src/client/efs_fuse/write.c` (`fuse_write_admit_run`): a flush that returns `EFS_ERR_NOMEM` while the refusal count moved
  ends the drain pass and waits (woken by the free, up to the caller deadline, `write-pressure-exhausted` and EAGAIN as
  before). A NOMEM with no budget refusal stays `-ENOMEM`.
- `src/client/bufpool.c` (`BUF_PARITY_RESERVE`): a drain copy (a chunk-sized allocation under the drain flag) leaves
  `EFS_WRITE_PIPELINE x EFS_CHUNK_SIZE` = 32 x 128 KiB = 4 MiB of the 64 MiB headroom for the parity fragments of PUTs in flight; parity itself
  (half a chunk, charged a chunk) may use all of it. This is a smaller limit for copies, not a larger one. `scratch_room_locked` wakes on room
  for a copy plus the reserve. A first version reserved 2 MiB (parity counted at 64 KiB); the `reserve` unit mode caught that the pool charges
  a whole chunk per fragment.
- What the reserve covers, and what it does not: parity is taken by the PUT pool, `EFS_WRITE_PIPELINE` = 32 workers for the whole process (`g_put_pool`),
  each holding one fragment at a time: 32 x 128 KiB is the reserve. It is not a bound on all parity: `put_pool_run` runs a batch of one inline on the
  caller (`src/client/write.c:9338-9345`), and foreground `dcache_flush_slot_inner` takes parity too (`:7571` via `:5328`), both under the drain flag
  on top of the 32. When those exhaust the headroom the PUT fails with NOMEM, the refusal count moves, and the flush is cut (below: no spin).
- Small budgets: `efs_buf_fit_memory` (`src/client/buf_memory_limit.h:152-165`) scales the drain headroom `g_drain` down with the cgroup limit, to as little
  as one chunk. A fixed reserve of 32 chunks would then refuse every copy (the first version did: `live + reserved <= hard - (33 - d)` for a headroom of
  d chunks). The reserve is `min(32 chunks, g_drain - 1 chunk)` (`parity_reserve_locked`), in `buf_alloc` and in `scratch_room_locked`. A copy and its
  parity need two chunks of headroom, so the smallest working headroom is 2 chunks: with 1 chunk the copy takes it and its parity is refused, on devel
  as well, and nothing publishes (nothing refuses such a budget; the pool only prints `buf-budget` for 0). The unit modes `small2` and `small4` publish with 2 and
  4 chunks. The reserve assumes 128 KiB chunks (`_Static_assert` where it is defined; the export chunk size is 128 KiB, `main.c:582`, `metadata.c:2324`):
  a parity fragment is told from a copy by length alone.
- `src/client/efs_fuse/append.c` (`pressure_flush_locked`): a cohort cut by NOMEM is REPORTed too: REPORT commits the PUT chunks
  and frees their local bodies (`dcache_note_committed`, then a progress event), the memory this writer can reclaim. A REPORT
  error wins, except BUSY, which leaves the cut NOMEM so the writer waits.
- Self-wake (no loop without progress): every closed PUT window is a progress event (`put_win_close`, `put_window.c:78`, called by
  `dcache_flush_complete` for success and failure alike) and wakes the caller's own waiter, because the self-exclusion covers capacity events only; its
  freed copies make room too. A cohort of n >= 1 copies whose PUTs all fail (inline parity refused) would therefore wake itself n times and start the
  next pass at once. A pass is now classified by `efs_dcache_puts_done()` (PUTs that succeeded, process-wide): if it moved the writer goes round
  again (it made progress); if not, `efs_buf_pressure_scratch(0)` leaves the waiter asleep unless another thread raised an event since the pass began
  (`foreign`, set where `pressure_changed_locked` wakes a waiter from a thread other than its own; the waiter arms `scratch` before the pass,
  `efs_buf_pressure_scratch_arm`). A lone writer has no other thread to raise an event, so a pass that published nothing but left room for a copy and its
  parity (`scratch_room_locked`, the room its own freed copies made) gets one immediate retry (`w->idle`, `bufpool.c` `efs_buf_pressure_scratch`); a second pass
  in a row that publishes nothing waits, for another thread's event or the deadline (EAGAIN). So at most 2 passes per wait without an event, and a transient
  failure (the unit mode `transient`: one writer, the first pass fails on parity, the second is clean) is admitted. `failput2` is the persistent case with room: 2 flushes, 1 wait.
- Precedence: a steal NOMEM set `pipe.rc` first and a later PUT storage error in the same pass did not override it, so a storage error would have been
  retried as a scratch wait; `flush_pipe_drain` now lets a non-NOMEM error replace a NOMEM. (A persistent storage error would have shown on the next pass
  without the NOMEM, so it could only be delayed, not hidden; fixed anyway.)
- A cohort cut by BUSY (a writer-owned chunk, `write.c:7105-7108`, or the deadline, `:7774-7778`) gets no REPORT and `write()` returns EAGAIN at once
  (`efs_fuse/write.c` rc handling): unchanged. BUSY is not a scratch refusal, and EAGAIN is the existing answer to a skipped stripe or an owned chunk.

## Tests

`tests/test_k170_drain_scratch.py` (budget row, `make test`, ASan list): the real `bufpool.c`, `fuse_write_admit`,
`fuse_write_admit_run`, `fuse_pressure_flush` and `pressure_flush_locked` on real threads. The flush stub models
`efs_dcache_flush_pressure_ino`: copies from the real pool, a pool-worker thread that PUTs and takes each parity fragment under the drain
flag, the copies freed by the flushing thread, a progress event per closed PUT window; REPORT (3 ms) commits the bodies, which the writer's trim
frees. The assertions count events (flushes, cond waits, REPORTs); the only time bound is the 200 ms deadline of the `deadline` mode.

| Mode | What it shows | devel | with the fix |
| --- | --- | --- | --- |
| `scenario` | 16 writers, 16 dirty files of 32 chunks, drain headroom for 8 cohorts: all admitted | ENOMEM | 16 of 16 admitted, slowest 4 to 8 ms (100 runs) |
| `partial` | 24 copy slots left above the reserve: the cut cohort PUTs and is REPORTed, the write is admitted | fails | passes |
| `deadline` | scratch never returns: one flush, one cond wait, EAGAIN at the 200 ms deadline | ENOMEM at once | EAGAIN, 1 flush, 1 wait |
| `failput` | copies fit, other parity takers hold the headroom, every PUT fails: no room, no foreign event: one wait to the deadline | does not build | EAGAIN, 1 flush, 1 wait |
| `failput2` | two passes in a row publish nothing with room available: one retry, then the wait | does not build | EAGAIN, 2 flushes |
| `precedence` | `flush_pipe_drain` (extracted from client `write.c`): a storage error replaces a scratch NOMEM, the first error stays | does not build | passes |
| `transient` | lone writer, first pass fails (refused parity, room exists), second is clean | does not build | admitted, 2 flushes |
| `mask` | real malloc failure next to another thread's budget refusal | does not build | ENOMEM at once |
| `late` | scratch freed by another thread once the writer waits (an event, no timer): admitted | ENOMEM | passes |
| `reserve` | 32 parity fragments succeed after copies filled the headroom | does not build | passes |
| `small2`, `small4` | a 2 or 4 chunk headroom still publishes | does not build | passes |
| `reportbusy`, `reporterr` | REPORT after a cut: BUSY keeps the scratch pass, an error is returned | does not build | passes |
| `malloc` | a real malloc failure is still ENOMEM, at once | passes | passes |
| `wake` | scratch freed wakes a waiter that asked and no other; room found at registration | does not build | passes |

Mutants, `scripts/evidence/k170/drain_scratch_mutants.py` (29; the unmutated tree must pass every mode first; only a failed assertion counts as KILLED, a build error or a hang
is NOT-A-KILL; 29 of 29 KILLED at the head of the current round): wake clause dropped, room ignores the parity reserve, copies take the parity headroom, scratch flag never cleared,
malloc failure counted as a refusal, prefetch refusal counted, cut continues instead of waiting, scratch room wakes every waiter, cut
cohort not reported, every NOMEM waits, no wait, refusals not counted, scratch never registered, scratch pass never armed, foreign flag never cleared, stripe unlock not foreign, retry unlimited, unpublished pass retries at once, published pass waits, own events foreign, reserve not capped, REPORT error dropped, BUSY REPORT replaces NOMEM, NOMEM hides a storage error, later error replaces the first, completed PUTs not counted, heap malloc failure counted.
Not mutated (the stub's REPORT never fails or returns BUSY): the BUSY and error handling of the REPORT after a cut. `scripts/evidence/k153/pressure_mutants.py` had its `wake without room filter` pattern updated to the new
predicate text and still kills it.

Soak diagnostics kept working: `scripts/evidence/enomem-admission/discriminator.py` rewrites the new `pressure_flush_locked`
(stage 2 and 3 records unchanged), `scripts/evidence/enomem-branches/run.py` mode 4 now expects the cut cohort to be reported
and its 28 controls pass; the ENOMEM stage tests of `scripts/evidence/enomem-admission/test_discriminator.py` pass with
`CC="cc -Wno-misleading-indentation"` (the stub in `run.py` warns under gcc 11 on devel too).

## Runs

### Final head (after the review: parity reserve of 4 MiB)

Host: node9900 (192 CPUs, TCP, 3 loopback members, one mount, ior 4.0.0, easy write 2 MiB transfers, 512 MiB per task, hard phase 10 segments),
harness `scripts/evidence/ior/ior_scaling.py` of session P1 used unchanged. Trees: devel `ec999268e` against branch `claude/k170-write-enomem`
at the merge of devel plus `12b5d017a` (the later commits are docs). Reproduce with the script of the run (committed copy:
`scripts/evidence/k170/pairs.sh`), alternating devel and fixed, five pairs of 32 tasks; every run checks `/proc/loadavg` (under 2) and
records `screen -ls` and the foreign processes first; `valid` in `result.json` is true only with none.

| Pair | Order | devel MiB/s | fixed MiB/s |
| --- | --- | --- | --- |
| 1 | devel, fixed | write() ENOMEM (`write-admission-fail ... stage=buffer rc=-12`, ior `Cannot allocate memory`) | 439 |
| 2 | fixed, devel | 467 | 424 |
| 3 | devel, fixed | 449 | 451 |
| 4 | fixed, devel | 457 | 463 |
| 5 | devel, fixed | 407 | 442 |

Failures: devel 1 of 5, fixed 0 of 5; no `write-pressure-exhausted` line in any run, so no writer waited out its deadline. Easy write median
and range: devel 453 (407 to 467, four completed runs), fixed 442 (424 to 463, five). The fix is about 2 % lower at the median, inside the
spread of either tree (about 60 MiB/s); five pairs cannot show a difference of that size. The earlier busy-host runs (14 runs, all
`valid: false`, other sessions' gates on the host) showed the same shape and no failures; they are not evidence.

Gates, final head (node9900 unless stated): unit test PASS (modes `wake malloc partial late reserve deadline scenario`); mutants 13 of 13 KILLED (runner counts only a failed
assertion); `scripts/evidence/k153/pressure_mutants.py` exit 0; `scripts/make_test_summary.sh` 685 commands, 1 failure under a loaded host
(`tests/test_u4_wait_queue.py`: its witness runs a compiled lock-queue check with `timeout=5`, `scripts/evidence/u4/wait_queue_witness.py:125`; it
touches `raft_host.c` and the lock queue, nothing in the buffer pool or the pressure wait, and it passes alone, and the full suite on fstor007 at the final head is 685 commands, 0 failures, 3 NOTRUN host limits, 70 s), TSan 70 run 0 failed, ASan 85 run 0
failed. TSan has 70 not 71 runs because the `tests/test_k170_drain_scratch.py` entry stays out of its list (`atomic_thread_fence` in `bufpool.c` is
refused by `-fsanitize=thread`); the earlier run had 71; the one-run difference was not investigated (the devel merge changed the catalogue in between).

### Earlier runs (before the parity reserve; `f7376a7f0` and its parents)

Environment: node9900 (192 CPUs) and fstor007 (96), `make efsd efs-fuse efs-mgmt`, private ports 19300 on, harness
`scripts/evidence/ior/ior_scaling.py` of session P1 (used, not changed), ior 4.0.0, one mount, default dcache limits
(hard 256 MiB, drain 64 MiB, read 64 MiB), easy write 2 MiB transfers, 512 MiB per task. The unfixed tree is devel `d8c094684` (build id `k170devel`); the fixed tree is branch `claude/k170-write-enomem` at the head
named in the report (build id `k170fixed`), both built on node9900 from copies of the fstor007 test trees (the unfixed tree is the fixed tree with the `src/` diff of the fix reversed, which gives devel `src/` byte for byte). Reproduce with
the harness's own command, one tree per variant, `python3 scripts/evidence/ior/ior_scaling.py run --tree T --ior $HOME/efs-tools/ior-4.0.0/bin/ior
--mpiexec $HOME/anaconda3/bin/mpiexec --out OUT --work /tmp/efs-k170-work --tag TAG --members 3 --runs 1 --np N --easy-t 2m --easy-b 512m
--hard-s 10 --port-base 19300` (the hard phase is shortened to 10 segments; the harness is session P1's, used unchanged and copied into each
tree). Each run is a fresh cluster. `uptime` and the gate processes were recorded before each run; the first 17 runs below ran
between 22:55 and 23:10 local, the 8 timed rounds after 00:00 (outside the packer's compaction window) and interleaved.

| Tasks | Tree | Runs | write() ENOMEM | Easy write MiB/s (each run) |
| --- | --- | --- | --- | --- |
| 16 | devel | 8 (4 before 23:00, 4 after midnight) | 1 (first run after midnight, host idle) | 480, 501, 465, 454 (first run), 488, 447, 453; the failed run has no figure |
| 16 | fixed | 7 (3 + 4 after midnight) | 0 | 478, 464, 439; after midnight 496, 465, 447, 424 |
| 32 | devel | 3 (+1 on fstor007 with the trace build) | 1 of 3 (and the fstor007 run) | 414, 472 (the failed run has none) |
| 32 | fixed | 5 | 0 | 451, 423, 420, 443, 416 |
| 8 (control) | devel / fixed | 1 / 1 | 0 / 0 | 462 / 473 |

After midnight, the interleaved np16 rounds: devel 488.6, 447.1, 453.5 (median 453.5) against fixed 496.0, 464.9, 447.0, 424.1 (median
455.9); the spread of either tree is about 65 MiB/s, so no throughput difference is shown. The fixed runs had no
`write-admission-fail` and no `write-pressure-exhausted` line (checked in all 13 fixed runs),
so no writer waited out its deadline. The failing devel run at 16 tasks printed one `write-admission-fail ... rc=-12` line and ior ended
with `Assertion rc >= 0`. Its client log was not traced (the trace build is a separate tree); the trace identifies the site for 32 tasks only.

Gates, fstor007 (Python 3.9, gcc 11; `scripts/make_test_summary.sh`, `EFS_TEST_TARGET=test`, 6 jobs, 72 s): 674 commands, 1 failure,
3 NOTRUN (host limits: cluster scripts, valgrind, RDMA). The one failure, `tests/test_concurrent_create_observer.py`
("unreviewed suite ... pinned hash"), is on devel as well (its pin of `tests/posix/posix_suite.py` is stale; the file is not touched here).
`python3 tests/test_make_test_recipe.py` fails on devel too (two Makefile commands without a budget row,
`tests/test_soak_roundtrip_phase_only.py` and `tests/test_truncate_capture.py`); my test has its row and its Makefile line.
`tests/sanitizer_check.sh tsan`: 71 run, 0 failed; `asan`: 85 run, 0 failed; the new test under ASan and UBSan alone: PASS (the entry is
in the ASan list only: `-fsanitize=thread` refuses `atomic_thread_fence` in `bufpool.c`, as for the K153 tests). `scripts/evidence/k153/pressure_mutants.py`:
exit 0; `tests/test_pressure_signals.py`, `tests/test_pressure_contention.py`, `tests/test_pressure_notifications.py`, `tests/test_pressure_wait_budget.py`,
`tests/test_pressure_admission.py` and `tests/test_pressure_cohort.py` pass (the last three needed stubs for the two new pool calls).
Mac: `sh scripts/rebuild-code-graph.sh`, `python3 tests/test_code_graph.py` PASS, `make docs-check` PASS.

Raw output, not in Git: `~/efs-artifacts/k170-20261124/` on the shared home of node9900 and fstor007 (`SHA256SUMS` lists every file; the final-head runs are in `final`, `pairs`, `fstor-final`, the superseded attempts in `final-try1`, `final-try2`; the older ones below). Sub-directories: `trace16`, `trace32` (the traced
runs), `devel-np*`, `fixed-np*`, `timed-*` (the ior runs; each holds `result.json`, the ior, member and client logs and `host.before`),
`gate*`, `final-summary`, `san`, `san2`. The sanitized build trees were deleted from `san*` before hashing. The traced tree is devel plus
`scripts/evidence/k170/trace-sites.patch`, applied with `patch -p1` (it only adds `k170-trace` log lines at the ENOMEM sites and at refused
`buf_alloc` calls; it does not apply to a later tree).

Scripts added: `tests/test_k170_drain_scratch.py`, `scripts/evidence/k170/drain_scratch_mutants.py`,
`scripts/evidence/k170/trace-sites.patch`. Edited evidence scripts: `scripts/evidence/k153/pressure_mutants.py`,
`scripts/evidence/enomem-admission/discriminator.py`, `scripts/evidence/enomem-admission/test_discriminator.py`,
`scripts/evidence/enomem-branches/run.py`.

## Replay delta on `ced200c52` (2026-11-26)

Verdict: **PASS on Mac unit controls; every host gate NOTRUN.** Item: [K170](../k/K170.md). Branch `claude/k170-delta`, on devel
`ced200c52`; code is the commit that adds this section.

Defect (found by reading, shown by test): the pressure REPORT can replay STALE chunks, and `replay_span_without_body` and
`dcache_replay_stale_ex_budgeted` returned `EFS_ERR_NOMEM` for a buffer the budget refused. The REPORT ran outside the pressure
allocation scope, so `fuse_write_admit_run` gave the writer ENOMEM. The fork point `da0e6577f` counted these refusals (a pool-wide
drain counter) and waited; `2efeda7c4` replaced the counter with a scope the replay never enters.

Change: the three replay buffers return the allocator's result; `efs_client_report_pressure_ino` opens the scope; `replay_fan_run`
carries the scope and the submitter's waiter to its threads, so a replay thread's free of a buffer it could not use is not another
thread's event (otherwise the new wait would re-run the pass at once while the headroom stays full); a replay's real error replaces a
budget cut; a REPORT budget cut does not replace the flush's real NOMEM.

Environment: macOS arm64, Apple clang, Python 3.15; no cluster, mounts or network. Commands, from the tree:

    python3 tests/test_k170_replay_refusal.py
    python3 tests/test_replay_fan_budget.py

| Control | Result |
| --- | --- |
| `refused`, `own`, `keep` on `ced200c52` source (`K170_MODES=<mode>`) | each FAILS on an assertion (`refused`: pressure REPORT rc is NOMEM) |
| `malloc` on `ced200c52` source (control) | passes |
| all four modes and the fan test with the change | PASS |
| 14 single-line reversions of the change, each against one of the two tests | 14 fail on an assertion; both tests pass unreverted |

Follow-up commit `9e1ebbe7d` renames one local in `efs_client_report_pressure_ino` and gives
`scripts/evidence/k170/drain_scratch_mutants.py` and `scripts/evidence/enomem-admission/discriminator.py` the new
`pressure_flush_locked` condition (both refused the tree without it). On that tree: `drain_scratch_mutants.py` 37 of 37 killed;
`enomem-admission/test_discriminator.py` and `enomem-branches/run.py` PASS (28 cases); `k153/pressure_mutants.py` exit 0 with
14 killed and 1 survivor (signaler fence), against 13 and 2 (signaler and waiter fence) on `ced200c52`. Read and gate the branch head.

Review nits (same day, after the Opus review of `fbccb99f0`: merge with nits). Same Mac environment.

* One order in the replay fan, at the claim loop's deadline and at a replay's result: real error, then budget cut, then BUSY; the
  first of a rank stays. A cut leaves the REPORT unchanged and the writer waits within its own deadline. BUSY is transient to
  `efs_client_rpc_report_resolve`, which ends as EIO if the completion allowance is spent too, although the host's STALE was definite
  (from reading; no test drives that EIO). Before, a returned BUSY replaced a cut and an earlier BUSY hid a later real error.
  `flush_pipe_drain` still lets BUSY replace a cut; not changed.
* The cut leaves each real function between the replay fan and the writer unchanged, one assertion per hop, in the harness that
  already runs that function:

| Hop | Test |
| --- | --- |
| `stale_repull_replay` returns the fan's result | `tests/test_stale_recovery.py` |
| `report_replay_snapshot`; the replay after a resolved PARTIAL | `tests/test_report_resolved_retry.py` |
| `report_dirty_ino_run`: the STALE round's replay and the one after a resolved PARTIAL | `tests/test_k122_report_loop.py` |
| `efs_client_rpc_report_resolve`: not transient, nothing asked or re-sent | `tests/test_w155_report_resolve.py` |
| `report_dirty_ino_complete`, `efs_client_report_pressure_ino` | `tests/test_report_resolved_retry.py` |

* `python3 scripts/evidence/k170/replay_delta_mutants.py`: 27 single-line or single-condition changes (the 14 of the table above,
  with the two order patterns moved to the new condition, 5 more to the order, 8 remapping the cut at a hop) each fail an
  assertion; each of the six tests passes unchanged first.
* Python 3.9.6 (`/usr/bin/python3` on the Mac): the six tests above and `test_k170_replay_refusal.py` run and pass; the changed
  evidence scripts compile.
* At the same tree: `tests/test_bufpool.c` (compiled with Apple clang) OK; `drain_scratch_mutants.py` 37 of 37 killed;
  `enomem-admission/test_discriminator.py` and `enomem-branches/run.py` PASS (28 cases); `k153/pressure_mutants.py` exit 0 with
  13 killed and 2 survivors (signaler and waiter fence); of 274 `tests/test_*.py` that read client sources, 25 fail on the Mac,
  the same 25 with the same last line on `f496a33c8`.

Limits: the chain is checked hop by hop, never as one run. Not exercised: the real STALE send, the real repull, `report_retry_pause`,
and the replay PUT's parity allocation in `dcache_put_now_budgeted` (with what the replay bodies do with its result on the way back).
How often a STALE replay meets a full headroom was not measured. At that round the new test was in no sanitizer list and had not been
compiled by gcc with `-Werror` (both done since). `fsync()` and `close()` never return `ENOMEM` now: a budget refusal waits there and at
the deadline gives `EIO`, the data still dirty ([Review fixes](#review-fixes-identity-window-fsync-and-close-2026-11-27)).

Owed, recorded and not changed (review finding, from reading, no test): `pressure_changed_locked` leaves the replay threads' owner out
of `foreign` only, not of `changed`; `put_pool_thread` does not carry the owner; a replay PUT does not raise `g_puts_done`, so replay
progress is invisible to `published`. Residual case: a lone writer whose own REPORT is the only thing that can free memory waits to
its deadline. Under D64 (a write waits on acknowledgement progress, not a fixed deadline) that wait is the K171 work's to redesign.

## Stand-in reproducer on xorinox (2026-11-26)

Verdict: **NOTRUN: not a reproducer.** The stand-in did not fail on the failing control in 3 of 3 attempts, so it is not valid, shows
nothing either way about any tree, and no other arm was measured. Item: [K170](../k/K170.md), the row's ior reproducer. xorinox has no ior and no MPI.

Source: control `6ede10a1e` (arm C) run; `ced200c52`, `4d0cab866` and this branch's `1ce21185a` built, not run. Each from
`git archive <commit>`, `make -j16 efsd efs-fuse efs-mgmt EFS_GIT_ID=<commit>`, 3 warnings each. C binaries: `efsd` `f98c51ca...`,
`efs-fuse` `57093445...`.

Environment: Ryzen 9 7940HS (16 CPUs), 60 GB, no swap, Linux 6.12.0-211.67.1.el10_2, gcc 14.3.1, Python 3.12.15, libfuse 3.16.2, xfs on NVMe;
3 members on 127.0.0.1 ports 19000-19022, TCP, one mount, `--quota 200G`, buffered I/O, default dcache limits; cluster lifecycle
from `scripts/evidence/ior/ior_scaling.py`. Fresh stores per attempt; no efsd or EFS mount on the host before any attempt.

Workload (`scripts/evidence/k170/standin_writer.py`): 16 processes, a 512 MiB file each, 2 MiB `write()` from a random buffer,
released together by a pipe, `fsync`, `close`. Limit 200 s for the writers, 280 s for the attempt. One call is one attempt:

    timeout -k 15 280 python3 standin_writer.py run --tree <tree with .commit> --arm C --attempt N --out OUT --work WORK --port-base 19000
    python3 standin_writer.py summarize --out OUT
    python3 standin_writer.py selftest

Expected on a valid control: a `write()` ENOMEM in at least 2 of 3 attempts. Cleanup: the runner unmounts, stops its members and
deletes its work tree; the host's build directory was deleted afterwards.

| C attempt | `write()` ENOMEM | other errors, short writes | bytes of 8 GiB | wall s | MiB/s | `dcache-pressure` lines |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 0 | 0 | all | 128.2 | 63.9 | 5994, all `failed=body` |
| 2 | 0 | 0 | all | 134.4 | 60.9 | 6561, all `failed=body` |
| 3 | 0 | 0 | all | 114.0 | 71.9 | 5718, all `failed=body` |

Every member alive at the end, `efsd` and unmount rc 0, no `write-admission-fail` line.

Limits: the client does not log a drain-headroom refusal, so whether the failing path was entered is unknown. These rates are about
a seventh of the ior runs on node9900 above, and there the unfixed tree failed at 16 tasks in 1 of 8 runs. Raw logs (not in Git):
`/Users/mike/efs-artifacts/k170x-20261127/` and the same path under `$HOME/efs-artifacts/` on xorinox, `SHA256SUMS`
`4c3fbf42c0e03a2dc9086db49541c7a810a99605e461a94559d1316ef96f4a31`.

## ior comparison on node9900 (design fixed 2026-11-27)

Verdict: **NOTRUN: all 48 pairs ran and the comparison is not a reproducer.** The control showed ENOMEM in 2 of 48 attempts, under the
3 fixed for the [extension](#extension-to-48-pairs-fixed-2026-11-27), so devel's 0 of 48 shows nothing about the fix. The first 12
pairs had stopped at their own gate (control 1 of 12, under 2). Item: [K170](../k/K170.md), the row's ior reproducer on what
devel carries. Design: coordinator, fixed before the run; script `scripts/evidence/k170/ior_pairs.py`, whose header states the
counting rules. Outcome under [Result](#result-2026-11-27) (first 12 pairs) and [Extension result](#extension-result-2026-11-27) (all 48).

Arms: C = control `6ede10a1e`, D = devel `5360d98ee`. Shape: node9900, 3 loopback members on port base 19300, one mount, TCP,
ior 4.0.0, 512 MiB per task, 2 MiB transfers, default dcache limits, `--quota 200G`; one harness copy (arm D's
`scripts/evidence/ior/ior_scaling.py`, all four phases, hard phase 10 segments) for both arms. Order C D C D; 12 attempts per arm at
32 tasks, then 16 per arm at 16 tasks. An attempt starts when the 1-minute load is under 2 (up to 10 minutes, else the run stops).

Expected checks, fixed before the run: C shows ENOMEM in at least 2 of 12 attempts at 32 tasks, else the run stops there and proves
nothing (NOT A REPRODUCER). Valid and D with no ENOMEM in any attempt at both sizes: the row can move to VERIFY. Any ENOMEM on D, in
any call or phase: OPEN, with that attempt's logs. EAGAIN, EIO, short counts (K172, K176) and close failures (K171) are counted per arm
and not held against K170. An ior failure ends the attempt, so each arm also reports how many attempts finished the easy write; zero
ENOMEM on D is only as strong as that number. A void attempt (setup failure) or a load stop is not one of the counted attempts.
Limit: ior prints no errno for a failed `close()`, so an ENOMEM at close is seen only if the client log has an `rc=-12` line, which the
summary lists and does not count.

Commands of the first 12 pairs (script at `ee27e815a`), on the Mac in bash, from the root of a checkout that holds this script (ORCD access only through the coordinator's socket
wrapper `$O`):

    O=/Users/mike/git/efs/.claude/coord-scripts/orcd
    R=/tmp/efs-k170-ior-20261127
    build() { COPYFILE_DISABLE=1 git archive "$2" | gzip | $O node9900 "mkdir -p $R/$1 && tar -xz -C $R/$1 && echo $2 > $R/$1/.commit" &&
      $O node9900 "cd $R/$1 && EFS_FUSE_PREFIX=/data1/efs/deps/libfuse make -j32 efsd efs-fuse efs-mgmt EFS_GIT_ID=$2 > build.log 2>&1"; }
    build C 6ede10a1e; build D 5360d98ee
    $O node9900 "cat > $R/ior_pairs.py" < scripts/evidence/k170/ior_pairs.py
    $O node9900 "python3 $R/ior_pairs.py selftest | tail -1; ss -ltn | grep -c ':1930[0-2] '; df -h /tmp; screen -ls; pgrep -af 'efsd|efs-fuse|ior'"

On the host (expected before the start: `selftest ok`, no listener on those ports, no other session's cluster or gate):

    R=/tmp/efs-k170-ior-20261127; mkdir -p $R/tmp; cd $R
    SCREENDIR=$HOME/.screen screen -dmS efs-k170-ior bash -c 'unset EFS_FUSE_PREFIX; R=/tmp/efs-k170-ior-20261127
      A=$HOME/efs-artifacts/k170-20261124/ior-20261127; mkdir -p $A
      TMPDIR=$R/tmp python3 $R/ior_pairs.py run --harness $R/D/scripts/evidence/ior/ior_scaling.py --c $R/C --d $R/D \
        --ior $HOME/efs-tools/ior-4.0.0/bin/ior --mpiexec $HOME/anaconda3/bin/mpiexec --out $A --work $R/work >> $A/run.log 2>&1
      echo $? > $A/done'

Before the start, on the host, the classifier reads the captured ENOMEM failure of Nov 25 (pair 1, devel; its ENOMEM line has not
been a test fixture so far). Expected: `ior_enomem` and `client_enomem` both true. `unmount_rc` and `efsd_rc` show whether such a
failure leaves a client that stops cleanly; if not, the script's leftover check will stop the run at each such attempt.

    cd /tmp/efs-k170-ior-20261127 && python3 - <<'EOF'
    import glob, json, os
    from ior_pairs import classify
    d = glob.glob(os.path.expanduser('~/efs-artifacts/k170-20261124/pairs/ior-1-devel/*-n3-r1'))[0]
    read = lambda p: open(p, errors='replace').read()
    res = json.loads(read(d + '/result.json'))
    ior = {os.path.basename(p)[4:-4]: read(p) for p in glob.glob(d + '/ior-*.log')}
    print(json.dumps(classify(ior, read(d + '/efs-fuse-mnt0.log'), bool(res['errors'])), indent=1))
    print({k: res.get(k) for k in ('errors', 'unmount_rc', 'efsd_rc', 'MBs')})
    EOF

After the first pair, read its two rows: the easy write of a clean attempt is expected near the Nov 25 range (407 to 467 MiB/s), and the
two arms' `efsd` hashes differ. Expected duration 2 hours or more: the Nov 25 attempts at 32 tasks started about 3 minutes apart, load
wait included.

Afterwards: `cd $A && find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS`; copy `summary.txt`,
`attempts.jsonl`, `run.log` and `SHA256SUMS` to `/Users/mike/efs-artifacts/k170-20261124/ior-20261127/`. Cleanup: confirm no process
and no mount under `$R`, then `~/bin/edelete --force --delete /tmp/efs-k170-ior-20261127` (that exact path; other `efs-k170-*` trees
belong to others). The script removes a failed attempt's work tree itself after the same check.

### Result (2026-11-27)

node9900, 10:43Z to 11:53Z, script at `ee27e815a` (sha256 `0f7b7d68...f89b14a`). Binaries (sha256 prefixes; 3 build warnings per tree):
C `efsd` `565b524351a2cfcc`, `efs-fuse` `922a3431e4bcc38c`, `efs-mgmt` `eae1afe4ee2c`; D `efsd` `f2de90ee390ca52c`, `efs-fuse`
`50db9bea682e34c6`, `efs-mgmt` `8978803ebf0a`. Buffered I/O through the mount (no `O_DIRECT` in the logged write flags). The harness
counted no foreign process in any of the 24 attempts (it leaves out the orcd-mini client, which was on the host and was not touched). The 1-minute load
before an attempt was 0.91 to 1.98 (the 5-minute figure rose to about 7 from the run itself). Before the start the classifier found
`ior_enomem` and `client_enomem` both true on the Nov 25 capture, whose client and members had stopped with rc 0.

| Tasks | Arm | Attempts | ENOMEM | Short counts | EAGAIN, EIO, close, fsync, other | Easy write finished | Easy MiB/s median (min..max) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 32 | C `6ede10a1e` | 12 | 1 | 1 (the same attempt) | 0 | 11 | 427 (409..462) |
| 32 | D `5360d98ee` | 12 | 0 | 0 | 0 | 12 | 427 (399..455) |
| 16 | C, D | NOTRUN (the gate stopped the run) | | | | | |

The failure, `np32-09-C` (started 11:32:17Z, load 1.71), in the easy write: ior `write() ... failed Cannot allocate memory` and partial
writes of 1048576 of 2097152 bytes, then ior rc=143. The client log has 19 lines `write-admission-fail entry=write_buf stage=buffer
... rc=-12`, each with 29.1 to 29.8 s still left before its own deadline; the `dcache-pressure` lines around them read `failed=body`,
`request=5242880`, `limit=402653184`, `backing=335544320`. The client and the three members stopped with rc 0.
All 19 ior `partial write()` lines (8 returned 1048576 of 2097152 bytes, 11 returned -1) match one refusal each by offset: the
refused 1 MiB request is the second half of a short write or the start of a failed one. So the short counts are this ENOMEM, not a
separate error. The attempt's `valid: false` is the failed easy write itself.

Each attempt, easy write MiB/s and the 1-minute load before it:

| Pair | C MiB/s | C load | D MiB/s | D load |
| --- | --- | --- | --- | --- |
| 1 | 443.6 | 0.91 | 454.1 | 1.81 |
| 2 | 462.5 | 1.93 | 398.8 | 1.98 |
| 3 | 416.0 | 1.87 | 451.0 | 1.82 |
| 4 | 408.7 | 1.83 | 430.2 | 1.78 |
| 5 | 422.5 | 1.82 | 423.0 | 1.88 |
| 6 | 440.6 | 1.85 | 417.1 | 1.93 |
| 7 | 426.9 | 1.81 | 428.0 | 1.98 |
| 8 | 426.9 | 1.78 | 425.7 | 1.85 |
| 9 | ENOMEM, no figure | 1.71 | 421.4 | 1.58 |
| 10 | 457.3 | 1.74 | 454.7 | 1.97 |
| 11 | 433.1 | 1.70 | 436.5 | 1.95 |
| 12 | 423.5 | 1.72 | 406.7 | 1.80 |

Lines of `np32-09-C`: the first six that the classifier kept from `ior-easy_write.log`,

    WARNING: task 29, partial write(), 1048576 of 2097152 bytes at offset 16777216
    WARNING: task 0, partial write(), 1048576 of 2097152 bytes at offset 0
    WARNING: write(29, 0x7f6efda5c000, 2097152) failed Cannot allocate memory
    WARNING: write(29, 0x7fdd5e0e2000, 2097152) failed Cannot allocate memory
    WARNING: task 28, partial write(), 1048576 of 2097152 bytes at offset 10485760
    WARNING: write(29, 0x7f2c8183b000, 2097152) failed Cannot allocate memory

and from the client log, in order (date and the metadata fields cut):

    11:32:20.910Z dcache-pressure live=308674560 reserved=0 backing=335544320 limit=402653184 request=5242880 ... failed=body
    11:32:21.646Z write-admission-fail entry=write_buf stage=buffer ino=12325 size=1048576 offset=17825792 flags=32770 rc=-12 now_ms=6191000770 deadline_ms=6191030024
    11:32:21.647Z dcache-pressure live=335544320 reserved=0 backing=335544320 limit=402653184 request=5242880 ... failed=body
    11:32:21.647Z write-admission-fail entry=write_buf stage=buffer ino=86053 size=1048576 offset=1048576 flags=32770 rc=-12 now_ms=6191000770 deadline_ms=6191030024
    11:32:21.647Z write-admission-fail entry=write_buf stage=buffer ino=131109 size=1048576 offset=0 flags=32770 rc=-12 now_ms=6191000771 deadline_ms=6191030033
    11:32:21.647Z background-pressure ino=4133 rc=-2 retained

D's 0 of 12 shows nothing: an arm failing at C's rate seen here (1 in 12) would give 0 of 12 about one time in three, (11/12)^12 = 0.35.
If that were the true rate, a control would reach the 2 of 12 gate only about one time in four.

Raw output, not in Git: `~/efs-artifacts/k170-20261124/ior-20261127/` on the ORCD shared home; sha256 of its `SHA256SUMS`
`c426a9e73f6bd1e9bef81499585b8d13c9c5c7c38297d0cb562df79e0cf0edd1`, verified there; the failing client log
(`np32-09-C/np32-09-C-n3-r1/efs-fuse-mnt0.log`) `c28e85e6f1ee33085a669c304510c9eb9866aa761dadbdc84638a3d14824b9a7`. `summary.txt`,
`attempts.jsonl` and `run.log` are also under `/Users/mike/efs-artifacts/k170-20261124/ior-20261127/`, checked against those sums.
`/tmp/efs-k170-ior-20261127` was deleted (`edelete`, 0 errors); no process or mount of the run and no listener on a 19xxx port is left.

### Extension to 48 pairs (fixed 2026-11-27)

Verdict: **NOTRUN, run and not a reproducer** ([result](#extension-result-2026-11-27)). Fixed by the coordinator after seeing the first 12 pairs, which count in the result: 36 more alternated pairs at
32 tasks, same shape, same two commits, no 16-task block. Pooled, 48 attempts per arm. Valid if C shows ENOMEM in at least 3 of its
48. Valid and D with ENOMEM in 0 of 48: K170 moves to VERIFY. Any ENOMEM on D: the row stays OPEN, with that attempt's logs, whatever
C shows (this last clause was fixed with the script, before the start). C under 3 of 48 with D clean: the reproducer no longer
reproduces on this host and the coordinator decides the row on the deterministic tests. Other write errors are counted separately.

Worked out before the run, for a valid one (they do not apply to the result): chance of D passing with no change in behaviour: at a control rate of 1 in 12, 48 clean attempts occur about 1.5 percent of the time,
(11/12)^48; at the lowest rate that passes the gate, 3 in 48, about 4.5 percent, (15/16)^48. Both assume independent attempts, and
neither allows for the extension having been chosen after 12 clean D attempts were seen. At 1 in 12 the control meets the gate (2 or
more further failures in 36 attempts) about four times in five.

Devel moved to `04793a68d` (wave 131) after the first 12 pairs; `git diff 5360d98ee 04793a68d -- src/client efs_fuse` is empty, so D
stays `5360d98ee` for comparability.

Shared-host rule (coordinator, fixed after another workstream's compile was found on node9900 and before any extension attempt; it
applies to pairs 13 and up, in both arms; the first 24 rows predate it and count). The load and the `efsd`, `efs-fuse`, `cc1` and
`make` processes outside the run's own process tree are recorded at an attempt's start and end. An attempt that saw a foreign `efsd`
or compile process is `shared`: counted in neither arm and replaced after the plan, at most 12 replacements (a cap hit is reported).
`efs-fuse` is only recorded (the orcd-mini client is always mounted). An attempt starts only with the load under 2 and no foreign
`efsd` or compile; after 10 minutes without that the run stops. Two additions of the script's author: samples also every 5 s during
the attempt, and a D ENOMEM that falls in a shared attempt, with none in a counted one, makes the finished run UNDECIDED, never
VERIFY.

Aborted first start: 14:37:54Z, with another run (`append-q27-node9900`) compiling on the host; stopped at 14:38:08Z while the
harness was still waiting, no attempt launched, `attempts.jsonl` unchanged. `run.log` keeps the traceback of that stop.

Commands: script at `e14a2ff0d` (sha256 `1a966d0e...c9cf`); build both trees and copy it as above, at the same path `$R` (the first
run's trees were deleted), adding the first run's build times, `EFS_BUILD_TIME=2026-11-27T10:41:16Z` for C and `10:42:31Z` for D:
the build compiles its time in, and with those all six binaries came out byte-identical to the first run's (sha256 prefixes above).
Then, on the host, keep the first run's files under new names and resume into the same directory:

    A=$HOME/efs-artifacts/k170-20261124/ior-20261127
    for f in attempts.jsonl summary.txt run.log SHA256SUMS; do cp -n $A/$f $A/$f.first12; done; mv -n $A/done $A/done.first12
    sha256sum $A/attempts.jsonl.first12 $A/SHA256SUMS.first12   # 8f0efe9e..., c426a9e7...

and start the same screen command: the script skips the 24 recorded attempts and runs `np32-13-C` to `np32-48-D`. Expected duration
about 3.5 hours (the first 24 attempts took 70 minutes), more with replacements and waits. Afterwards `head -n 24 attempts.jsonl | sha256sum` still gives `8f0efe9e...`,
and the sums and cleanup are as above.

### Extension result (2026-11-27)

node9900, 14:46:04Z to 18:34Z (first attempt 14:51:45Z, after the load wait), script at `e14a2ff0d` (checked by hash before the start,
as were the six binaries and the first 24 rows). All 96 attempts are counted: **none was shared, none excluded, no replacement run**
(cap 12). Pairs 13 to 48: 879 host samples, no foreign `efsd`, `cc1` or `make` in any of them. The 5 s scan applies to those pairs in
both arms, not to the first 12.

| Tasks | Arm | Attempts | ENOMEM | Short counts | EAGAIN, EIO, close, fsync, other | Easy write finished | Easy MiB/s median (min..max) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 32 | C `6ede10a1e` | 48 | 2 | 2 (the same attempts) | 0 | 46 | 427 (372..464) |
| 32 | D `5360d98ee` | 48 | 0 | 0 | 0 | 48 | 419 (364..455) |

**Not a reproducer:** valid needed ENOMEM in 3 of the control's 48. D's clean arm is not evidence for the fix: an arm failing at the
control's observed rate would be clean in 48 attempts about 13 percent of the time, (46/48)^48, assuming independent attempts. The
coordinator decides the row on the deterministic tests. Write failures in the raw `ior` logs of all 96 attempts appear in
`np32-09-C` and `np32-24-C` only, and `write-admission-fail` lines in those two client logs only.

The second failure, `np32-24-C` (started 16:00:50Z, load 1.70), in the easy write: 10 ior `failed Cannot allocate memory` lines and 15
`partial write()` lines (5 returned 1048576 of 2097152 bytes, 10 returned -1). The client log has 15
`write-admission-fail entry=write_buf stage=buffer ... rc=-12` lines (the first at 16:00:54.050Z), each with 29.4 to 29.6 s left
before its own deadline, `dcache-pressure ... failed=body` lines before them and no `write-pressure-exhausted` line. The client and
the three members stopped with rc 0. Lines were not matched one to one by offset for this attempt.

All counts of the ior shape (512 MiB per task, 2 MiB transfers) on builds without the fix, node9900, attempts with ENOMEM per build:
16 tasks 1 of 1 on `ee69fc295` (`ctl2/np16-n3-r1`, the one such run in session P1's kept records; the row said 2 of 2 before) and
1 of 8 on `d8c094684`; 32 tasks 1 of 3 on `d8c094684`, 1 of 5 on `ec999268e`, 2 of 48 on `6ede10a1e`. 14 tasks, and 16 tasks at 1 MiB
transfers, passed one run each on `ee69fc295`.

Pairs 13 to 48, easy write MiB/s and the 1-minute load before the attempt (pairs 1 to 12 are in the table above):

| Pair | C MiB/s | C load | D MiB/s | D load |
| --- | --- | --- | --- | --- |
| 13 | 416 | 1.97 | 455 | 1.73 |
| 14 | 431 | 1.84 | 435 | 1.89 |
| 15 | 452 | 1.86 | 399 | 1.98 |
| 16 | 438 | 1.89 | 435 | 1.85 |
| 17 | 396 | 1.88 | 435 | 1.86 |
| 18 | 419 | 1.89 | 421 | 1.96 |
| 19 | 431 | 1.89 | 406 | 1.86 |
| 20 | 454 | 1.92 | 417 | 1.96 |
| 21 | 428 | 1.84 | 417 | 1.74 |
| 22 | 453 | 1.76 | 435 | 1.95 |
| 23 | 419 | 1.69 | 435 | 1.96 |
| 24 | ENOMEM, no figure | 1.70 | 449 | 1.56 |
| 25 | 434 | 1.74 | 426 | 1.88 |
| 26 | 464 | 1.76 | 430 | 1.81 |
| 27 | 445 | 1.72 | 429 | 1.71 |
| 28 | 399 | 1.99 | 433 | 1.78 |
| 29 | 398 | 1.73 | 384 | 1.78 |
| 30 | 443 | 1.69 | 436 | 1.97 |
| 31 | 394 | 1.95 | 364 | 1.69 |
| 32 | 391 | 1.86 | 391 | 1.95 |
| 33 | 430 | 1.97 | 400 | 1.76 |
| 34 | 388 | 1.76 | 380 | 1.74 |
| 35 | 372 | 1.96 | 402 | 1.87 |
| 36 | 399 | 1.99 | 430 | 1.87 |
| 37 | 418 | 1.93 | 420 | 1.81 |
| 38 | 420 | 1.98 | 397 | 1.99 |
| 39 | 441 | 1.90 | 408 | 1.70 |
| 40 | 454 | 1.92 | 390 | 1.79 |
| 41 | 377 | 1.86 | 375 | 1.73 |
| 42 | 420 | 1.93 | 387 | 1.92 |
| 43 | 428 | 1.76 | 403 | 1.77 |
| 44 | 401 | 1.77 | 397 | 1.86 |
| 45 | 433 | 1.89 | 375 | 1.75 |
| 46 | 442 | 1.84 | 401 | 1.90 |
| 47 | 402 | 1.98 | 376 | 1.77 |
| 48 | 407 | 1.88 | 400 | 1.88 |

Raw output, not in Git: the same directory, `~/efs-artifacts/k170-20261124/ior-20261127/` on the ORCD shared home (305 MB). sha256 of
its final `SHA256SUMS` (1228 files, verified there) `8211dd8ece9b2bcad8a80e9dc5c760e8a1d6f726666586ef3d6db1f021437aba`;
`attempts.jsonl` `25e1b59cd3fbcfeea7a1e252d0f834c190f9979cb3c740781714f658b32c6410`; client log of `np32-24-C`
`fbabe855c09b1b3c5d5713983df78f6456deb59dfdca69525f7a882d03ecb82a`, its `ior-easy_write.log`
`442e40d8389b16bd85fbe025db1b89091ee68aa73d32b621716ef8cde4dd415b`. The first run's records are kept as `*.first12` and `done.first12`
(`SHA256SUMS.first12`, `c426a9e7...`, lists them under their old names, and `attempts.jsonl` and `run.log` have grown since);
`done.aborted-1438` is the aborted start's. The first 24 rows of `attempts.jsonl` are unchanged (`8f0efe9e...`). `summary.txt`,
`attempts.jsonl`, `run.log` and `SHA256SUMS` are also on the Mac under `/Users/mike/efs-artifacts/k170-20261124/ior-20261127/`, with
the first run's under `*.first12`.

Cleanup (18:36Z): the run's screen had ended; no process had its executable or working directory under
`/tmp/efs-k170-ior-20261127`, and no mount of it was left; the tree was deleted (`edelete`, 0 errors). `efsd` count on the host 0. The
orcd-mini client mount (one `efs-fuse`), the other owner's `/tmp/efs-k170-q25-*` and a dead screen of another workstream were left alone.

## State on devel `0fc2c0748` (2026-11-27)

Verdict: **FAIL for the row's invariant; proposal OPEN.** Item: [K170](../k/K170.md). Mac, macOS arm64, Apple clang, Python 3.15; no
cluster, mount or network; no host run. Source: `claude/k170-ior` after merging devel `0fc2c0748` (`src`, `include`, `tests`,
`Makefile` identical to devel).

**Tests.** From the tree root, each `python3 tests/<name>.py`; all 23 PASS: `test_k170_drain_scratch`, `test_k170_replay_refusal`,
`test_replay_fan_budget`, `test_write_gate_refusal`, `test_put_pool_budget`, `test_append_prepared`, `test_append_reserve_budget`,
`test_append_extent`, `test_append_stage_order`, `test_write_acceptance_gate`, `test_write_budget`, `test_pressure_wait_budget`,
`test_pressure_admission`, `test_pressure_cohort`, `test_pressure_signals`, `test_pressure_notifications`,
`test_pressure_contention`, `test_stale_recovery`, `test_report_resolved_retry`, `test_k122_report_loop`, `test_w155_report_resolve`,
`test_client_memory`, `test_pub_units`. `scripts/evidence/k170/drain_scratch_mutants.py`: exit 0, 37 of 37 killed.
`scripts/evidence/k170/replay_delta_mutants.py`: exit 0, 27 mutants, 0 not killed. Linux, recorded and not rerun: `src` and `include`
equal `65615f71e`, whose full native suite (885 commands, FAIL 0, fstor007 and node9901) and ASan/UBSan and TSan lanes (intel1) are in
the [append qualification](append-linux-qualification-20261127.md); `tests` has since gained only the two Stage 3 capture tests.

**On the old build `6ede10a1e`** (its `git archive`, with devel's `tests/` over it): `test_write_gate_refusal` fails on behaviour, but
with `EIO` where `EAGAIN` is expected, not on `ENOMEM`. `test_k170_drain_scratch` stops at a source-text check and
`test_k170_replay_refusal`, `test_replay_fan_budget`, `test_put_pool_budget` and `test_append_prepared` do not compile or slice there,
so they show nothing about its behaviour. Behaviour without the fix is shown by the mutants above, by the recorded `ENOMEM` column of
[Tests](#tests) (an earlier version of the drain test, on devel before the fix) and by the recorded `ced200c52` failures of
[Replay delta](#replay-delta-on-ced200c52-2026-11-26).

**Open path.** The open paths rest on a unit probe with storage and publishing stubbed, built on the Mac only; two of the four rows
below are read from the code, not run. At `a19c30281`, `python3 scripts/evidence/k170/open_flush_probe.py` exits 1 (also under Python 3.9.6;
the probe became `tests/test_k170_open_flush.py`, [fix](#fix-for-the-open-paths-2026-11-27)):

    held=2528 unit_flush: write #8 returns -12; append burst flush: rc=-2, write() returns -12 (ENOMEM=-12)

It runs the real pool, unit table, flush functions and the two FUSE callers; the dirty copy is its one allocation, PUT, REPORT and
locks are stubs. Controls: with the whole budget held, the pressure flush returns the budget status (the writer waits); with it free,
both paths succeed. The pressure allocation scope is opened for admission's pressure flush, the replay fan, the pressure REPORT and the
PUT pool, not for `efs_dcache_flush_ino`, so a refused drain copy there is `EFS_ERR_NOMEM` and `fuse_stat_errno` makes it `ENOMEM`.
In system-call terms, while no drain copy fits the budget:

| `write()` | Where | Returns | Shown by | Stored data (from reading) |
| --- | --- | --- | --- | --- |
| Multi-chunk writes that share chunks (not aligned to the 128 KiB chunk, or overlapping), once the unpublished unit would pass 64 chunks | `fuse_unit_begin` | `ENOMEM` | probe (1 MiB writes at offset 4096: the 8th) | nothing of this write accepted; pending data stays cached |
| `O_APPEND`, at the periodic publication (32 appends or 1 s) | `append_publish_burst` | `ENOMEM` | probe (burst decision stubbed true) | nothing accepted, nothing reserved |
| `O_APPEND` that finds pending units at reservation | `append_reserve_offset`: its failed flush leaves the loop, and a status other than BUSY returns `-EIO` | `EIO` | reading | nothing accepted, nothing reserved |
| `O_SYNC` / `O_DSYNC`, the flush after the data was accepted | `efs_fuse_sync_write_result`, `efs_fuse_fsync_ino` (any failure but quota is `-EIO`) | `EIO` | reading | the bytes were accepted into the cache before the flush failed; whether they are published later was not checked |

A refused copy returns before the chunk's dirty mark is cleared (`dcache_steal_dirty_budgeted`). By the same reading `fsync()` returns
`EIO` for this refusal; it is not a `write()` and is not this row. The easy-write phase of the ior shape (chunk-aligned 2 MiB
transfers, one file per task) never merges units, so it does not reach the first line. The hard-write phase (47008-byte records of
many tasks into one shared file) crosses chunk boundaries with writes that chain units together: by reading a candidate mounted
shape, not run. A multi-chunk write while an append is being prepared on the same file reaches the first line's flush too (reading).
Of this round's append commits, `d12219d21` changes the client append and write paths, the server's append check and their tests,
`548fe07a7` one test expectation and `141995d24` evidence scripts; the probe still fails on the source that has them.

Not checked: any mount; the probe under gcc or on Linux (built with Apple clang, warnings off).

**The FAIL case (charged-drain release).** On `6c96f545`, 32 writers with the drain fault hook: the release was logged only after the
30 s write deadline, one `write()` returned `EIO` with 0 bytes and another `EAGAIN` (no `ENOMEM`); the 32 writers can occupy all 32
FUSE workers, so the release is not a fair test in that shape
([qualification](k170-linux-qualification-20261125.md)). A deadline-to-`EIO` defect found afterwards is fixed (`7aed3306`, in devel,
`test_write_gate_refusal`); it is not proven to be that `EIO`. Five repeats of the old timing on a diagnostic branch of `6c96f545`
gave `EAGAIN` and no `EIO`. The 16-writer release and deadline cases pass (`7aed3306`; `O_APPEND`
on `65615f71e`). The 32-writer form is NOTRUN on current source, and no test shows it failing today.

**Fix size (done on a branch since: [Fix for the open paths](#fix-for-the-open-paths-2026-11-27)).** One wait-and-retry within the write's deadline around the flush, for `fuse_unit_begin` and the append
callers (the sync write shares `fsync`'s flush), with this probe turned into a test: one session. The care point: the writer holds its
admission reservation while it would wait, and close and `fsync` share the same flush. K171 adds wait scopes around these entries,
but as of `176d6b2c7` no caller here waits on a refused copy ([below](#k171-and-the-open-paths-2026-11-27)).

## K171 and the open paths (2026-11-27)

Verdict: **FAIL: K171 as of `176d6b2c7` leaves all four open paths as they are; K170 needs a separate fix after it.** Items:
[K170](../k/K170.md), [K171](../k/K171.md). Mac only (macOS 27.2 arm64, Apple clang 21.0.0, Python 3.15.2 and 3.9.6); no cluster,
mount or host run. Sources, read through git from the unmerged branch `claude/k171-close-deadline-75ee53`: `c7241ac62` (the commit
asked about, based on devel `5360d98ee`) and `176d6b2c7` (its head after it merged devel `0fc2c0748`). K171 is not complete (its own
page: change 1 lacks commits 3 to 5, and the entry-scope commit can be dropped alone), so this does not predict what finally lands.

**Why.** K171's statement that a `write()` whose buffer drain got BUSY now waits is, by reading, about the drain inside write
admission: `fuse_write_admit_run` goes on to its wait on BUSY inside a wait scope. The open paths do not get BUSY. A refused drain
copy is still `EFS_ERR_NOMEM` (the pool's status line is unchanged and the pressure allocation scope is opened at the same four
places), and none of the four callers gained a branch for it.

| Open `write()` path | `c7241ac62` | `176d6b2c7` | Shown by |
| --- | --- | --- | --- |
| Multi-chunk writes that share chunks, unit past 64 chunks | still `ENOMEM`, no wait for room | still `ENOMEM`, no wait for room | probe |
| `O_APPEND` periodic publication | still `ENOMEM`, no wait for room | still `ENOMEM`, no wait for room | probe |
| `O_APPEND` that finds pending units at reservation | the path is not in this source (it predates `d12219d21`) | still `EIO` | reading; the probe cannot tell, it does not run this path |
| `O_SYNC` / `O_DSYNC` | still `EIO` | still `EIO` | reading; the probe cannot tell, it does not run this path |

**Probe.** `scripts/evidence/k170/open_flush_probe.py` (at `a19c30281`) compiles in the real `progress.c` where the tree has it, reads the real
monotonic clock (the former constant would have put K171's scope end in the past) and exits 2 when it has not ended after 20 s
(checked with a copy whose dirty copy sleeps: exit 2). On both commits and on this branch's devel source it printed the line above
and exited 1 at once, with the scope's end 30 s away. From this branch's root, then remove the temporary directories:

```bash
for c in c7241ac62 176d6b2c7; do d=$(mktemp -d); git archive $c src include tests | tar -x -C "$d"; mkdir -p "$d/scripts/evidence/k170"; git show a19c30281:scripts/evidence/k170/open_flush_probe.py > "$d/scripts/evidence/k170/open_flush_probe.py"; python3 "$d/scripts/evidence/k170/open_flush_probe.py"; echo "$c exit $?"; done
```

**Limits.** Storage and publishing are stubs: writeback sync, the append lock, put windows, PUT, REPORT, the dirty set and the dirty
copy (modelled by its one allocation). K171 changes the waits in writeback sync, the put window, PUT and REPORT, and the probe runs
none of them, so whether a mount under K171 still reaches the refused copy (those waits may free buffers first) is not checked.
By reading on both commits: `dcache_steal_dirty_budgeted` still allocates the copy before it clears the dirty mark and returns the
allocator's status; `dcache_steal_dirty`, `dcache_flush_ino_pass`, `flush_pipe_drain` and `efs_dcache_flush_ino` pass that status up
with no retry or wait for room (the drain first finishes the copies already taken). For `O_SYNC`, `efs_file_sync_error` answers `EIO` for a recorded writeback error or a stalled inode and otherwise
passes `NOMEM` on, which `efs_fuse_fsync_ino` makes `EIO`.

## Fix for the open paths (2026-11-27)

Verdict: **PASS at unit level on the Mac**; Linux and mounted runs [below](#open-path-fix-linux-and-mounted-runs-2026-11-28). Item: [K170](../k/K170.md). Branch
`claude/k170-flush-wait`, cut from K171's `66a9d3721`; not merged.

**Change.** The four `write()` paths call `efs_append_flush_report_write` (`src/client/efs_fuse/append.c`). It opens the pressure
allocation scope, so a refused buffer is a budget cut and a real allocation failure stays `ENOMEM`. On a cut it registers the
buffer-pressure waiter of write admission, runs the flush and REPORT again with the waiter armed, and then sleeps until room or
progress, with no append stripe held and no drain copy of its own. It states a request no budget can hold
(`efs_buf_pressure_need(UINT64_MAX, 0)`), so it is never the queue head and blocks no reservation, and a release wakes it only
when a drain copy fits; progress events still wake it, as they wake admission. Without that call every free by any thread re-ran
the flush: 1237 passes in 200 ms in the test's `noise` mode. The wait ends at the write's deadline at the latest (K171's scope; no new constant, sleep or bound).
One line per write that waited: `write-room-wait`.

| `write()` while no drain copy fits | During the wait the writer holds | At the deadline | Why that errno |
| --- | --- | --- | --- |
| Unit past 64 chunks | its admission and REPORT reservations | `EAGAIN` | nothing of this write accepted; admission gives the same answer for the same cause |
| `O_APPEND` periodic publication | those, the prepared stage; the file's burst stays "publishing", so other appenders poll | `EAGAIN` | nothing accepted, nothing reserved |
| `O_APPEND` finding pending units at reservation | those, the stage, one append identity slot | `EAGAIN` (`EIO` if an earlier attempt had already sent a reserve) | nothing accepted, nothing reserved |
| `O_SYNC` / `O_DSYNC` | no reservation (released before the sync) | `EIO` | the bytes are accepted but not durable; a retry of an append would add them twice |

`EAGAIN` on a blocking descriptor is not a POSIX answer; it is what this client's write admission already returns when its 30 s end.
A write whose first flush ends in a deadline `EBUSY` without ever being refused room is unchanged (`EBUSY`); one that has waited
answers `EAGAIN`. Before the deadline none of these paths returns for lack of cache room. `fsync`, close, `fallocate` and `utimens` use the same flush
without the wait and still fail at once.

**Two writers.** A drain copy cannot spend a writer's reservation, so two waiting writers can together be the reason neither gets one.
Neither depends on the other to end: each wait ends at its own deadline and the write releases its reservation. Test `two`: both end by
the 300 ms deadline, no reservation left. Test `two_release`: the 300 ms writer gets `EAGAIN`, its release admits the other.

**Test.** `python3 tests/test_k170_open_flush.py` (unit level: real pool, progress waits, unit table, flush functions and FUSE callers;
storage, REPORT and append RPCs stubbed). For each of the four paths (and `O_DSYNC`): a copy that comes back admits the write; none by
the deadline gives the errno above after two passes; a real allocation failure does not wait. Also a session fence (`EIO`), `fsync`
unchanged, memory freed by other threads that fits no copy (`noise`: at most 3 passes), a copy refused twice with room and nobody
freeing (`transient`: one retry), a deadline that passes inside a pass after a wait (`late`: `EAGAIN`), and the two-writer cases.
A refused writer is also asserted to end within 5 s of its deadline.

**Run (Mac).** Tested source: `cb4979040` (`src` as in `a5d922c2b`; the later commit adds upper time bounds to the new test). macOS 27.2.1 arm64, Apple clang 21.0.0, Python 3.15.2; the test compiles its binary from that
source. No cluster, no mount, no fault build. All commands from the tree root.

| Command | Result |
| --- | --- |
| `python3 tests/test_k170_open_flush.py` | 22 of 22 modes pass; 6 further runs pass |
| the same with `EFS_TEST_SANITIZE=1`, then with `EFS_TEST_TSAN=1` | pass; 0 ThreadSanitizer warnings |
| `python3 scripts/evidence/k170/open_flush_mutants.py` | 13 mutants, 0 not killed |
| base control, below | 16 of 22 modes fail, 6 pass (`malloc` of the five paths, `fsync`) |
| the 23 tests named under [State on devel](#state-on-devel-0fc2c0748-2026-11-27) | 23 of 23 pass |
| `scripts/evidence/k170/drain_scratch_mutants.py`, `replay_delta_mutants.py` | 37 of 37 killed; 27 mutants, 0 not killed |
| `tests/test_k170*.py`, `test_k171*.py`, `test_*append*.py`, `test_*write*.py`, `test_*pressure*.py` and `test_fallocate_errno`, `test_k122_flush_direct`, `test_k159_lookup_retry`, `test_k167_truncate_estale`, `test_report_resolved_retry`, `test_report_pressure`, `test_stop_dirty_drain`, `test_truncate_admission` (at `a5d922c2b`) | 73 pass; `test_k171_close_slow_put` and `test_k38_shared_chunk_pressure` NOTRUN (they need a Linux build) |

On the base sources every release and deadline case of all four paths fails (`ENOMEM` or `EIO` at once), so the two paths that were only
read from the code are now shown at unit level:

```bash
d=$(mktemp -d); PYTHONPATH=tests python3 -c 'import csrc, subprocess, sys; [open(sys.argv[1] + "/" + m + ".c", "w").write("".join(subprocess.check_output(["git", "show", "66a9d3721:" + f], text=True) for f in csrc.MODULES[m][1])) for m in ("efs_fuse", "write")]' "$d" && EFS_FUSE_SOURCE="$d/efs_fuse.c" EFS_WRITE_SOURCE="$d/write.c" python3 tests/test_k170_open_flush.py; echo "exit $?"
```

## Open-path fix: Linux and mounted runs (2026-11-28)

Verdict: **Linux unit level PASS. Mounted, refusal forced by a fault hook with holds under 2 s: PASS for the `O_APPEND` reservation
path, thin for `O_SYNC`/`O_DSYNC`, the unit and periodic-publication paths not shown. Mounted with holds of 30 s: FAIL, the fixed
build returned `EIO` twice. Natural load: NOTRUN.** Item: [K170](../k/K170.md).

**The `EIO` that is left (both builds).** `write()` on an `O_APPEND` descriptor, while the client keeps every free drain buffer for
30 s, returns -1 with `EIO` and no byte of that call accepted (the writer's accepted length ends where the previous call did). POSIX
gives `EIO` for a physical I/O error; here nothing failed but time ran out. The client log shows the append reservation abandoned
(`append-abandon ... rc=0 retired=1`) for the same files at the same moment; the file was not read back, so what is stored past the
accepted length was not checked. Fixed build: 2 of 16 writers (log lines `03:07:58.726` to `.756`). Base build: the same
`retry-stop` and `append-abandon` pattern at `03:04:10` and `03:04:40`, with `EIO` writers. Details
[below](#the-30-s-hold-pair). It is not the refused-copy wait of this change: those writers logged no `write-room-wait` line then, and
`EIO` after a sent append reservation is how `append_reserve_offset` answered before. No owner yet.

| Condition | Base on the mount (holds under 2 s) | Fix on the mount | Mounted verdict |
| --- | --- | --- | --- |
| `O_APPEND` finding pending units at reservation | `EIO` in all three pairs | no failure; append and mixed files waited `rc=0` in pairs 1 and 3 (the line does not name its caller) | PASS: base fails, fix does not |
| `O_SYNC` / `O_DSYNC` | `EIO` in pair 3 only | no wait in the three pairs; one wait `rc=0` in the earlier 1 MiB pair | thin |
| Unit past 64 chunks | never failed with `ENOMEM` | one wait `rc=0`, in the earlier 1 MiB pair | not shown: the base failure is unit-level only |
| `O_APPEND` periodic publication | never failed with `ENOMEM` | `write-room-wait` does not name its caller, so an append file's line cannot be assigned to it | not shown |

**Source and builds.** Fix `bc61629a9` (the branch with devel `56c751ff9` merged; `src` differs from devel only by this change), base
devel `56c751ff9`. node9900 (192 CPUs, 376 GiB, `/tmp` on md RAID), gcc 11.5.0, Python 3.9.25, libfuse from
`/data1/efs/deps/libfuse`. Binaries (sha256 prefix): fix `efsd` `bd16a606`, `efs-fuse` `01caaa2b`, `tests/faults/efsd` `603ac755`;
base `efsd` `229a3f06`, `efs-fuse` `a54c2b0f`; fault builds (`EFS_FAULTS=1`) fix `efs-fuse` `afbb471d`, base `67b0928e`. Compiler
warnings: the same three in fix and base, none new.

**Tests (fix tree), all exit 0:** 82 test files (`tests/test_k170*.py`, `test_k171*.py`, `test_*append*.py`, `test_*write*.py`,
`test_*pressure*.py`, the 23 named under [State on devel](#state-on-devel-0fc2c0748-2026-11-27),
`test_k38_shared_chunk_pressure` and the other files of the Mac list above), including `test_k171_close_slow_put` and
`test_k38_shared_chunk_pressure`; the new test also with `EFS_TEST_SANITIZE=1` and `EFS_TEST_TSAN=1` (0 ThreadSanitizer warnings);
`open_flush_mutants.py` 13 mutants, 0 not killed. No log reports a skipped case.

**Mounted reproduction.** One client on three loopback members (TCP, `--quota 200G`), driver
`scripts/evidence/k170/open_flush_mounted.py` (its header describes the four writer shapes). Prerequisites: Linux, FUSE 3,
`~/bin/edelete`, ports 19100 to 19102 free. Each of the two commits gets its own plain tree and its own fault tree
(`git archive COMMIT | tar -x -C TREE`, the commit id written into `TREE/.commit`), built with:

```bash
EFS_FUSE_PREFIX=/data1/efs/deps/libfuse make -j32 efsd efs-fuse efs-mgmt efs-bench tests/faults/efsd
```

```bash
EFS_FUSE_PREFIX=/data1/efs/deps/libfuse make -j32 EFS_FAULTS=1 efsd efs-fuse efs-mgmt
```

Then, in the fault trees, alternating base and fix:

```bash
timeout -k 15 600 python3 scripts/evidence/k170/open_flush_mounted.py run --tree TREE --arm fix --attempt 1 --out OUT --work /tmp/DIR --port-base 19100 --hard-mib 128 --drain-mib 32 --per-shape 4 --pulse 2 3
```

`python3 scripts/evidence/k170/open_flush_mounted.py summarize --out OUT` prints one line per attempt. The driver removes its work tree
and stops its members; `OUT` holds the logs and `result.json`.

**Forced condition** (fault builds, budgets 128 and 32 MiB, 16 writers, every free drain buffer held for 2 s out of each 5 s; script
sha256 `9b473c27`). Every logged hold was under 2 s.

Pair 2 of the fix has no wait line, so by the rule above that attempt is NOTRUN (it did not fail either).

| Pair | Base: failed `write()` (of 16 writers) | Base: refused drain copies logged | Fix: failed `write()`, short writes, mismatches | Fix: `write-room-wait` lines (all `rc=0`) |
| --- | --- | --- | --- | --- |
| 1 | 2 `EIO` (mixed) | 2 | none | 3 (append 2, mixed 1; longest 104 ms, 7 passes) |
| 2 | 1 `EIO` (append) | 1 | none | 0 |
| 3 | 2 `EIO` (mixed 1, sync 1) | 2 | none | 2 (append 1, mixed 1) |

No writer of either build saw `ENOMEM`, `EAGAIN` or a read-back mismatch. A refused copy logs `dcache-flush-fail ... rc=-2` on the
base only; the fix logs the wait instead. One earlier pair of the same shape with 1 MiB `write()` calls (script before the
single-request change, so a failed second request shows as a short write): base 4 refused copies and 4 short writes (append 3, mixed
1); fix no failure and no short write, 5 waits covering all four shapes (unit, append, mixed, sync), all `rc=0`. In the three pairs
above the unit shape never waited, and the sync shape never waited in the fix attempts. The base never answered `ENOMEM` on the mount
(the unit and periodic paths); that stays shown by the unit test.

**Natural load** (plain builds, no hook, 32 writers, 1 MiB calls): budgets 32/32 MiB, two base and one fix attempt (a third base
attempt line is missing: the loop was stopped while it ran, its `result.json` is clean); 128/32 and 256/32 MiB, one base attempt each.
No failure, no refused copy, no wait: these loads never ran out of drain copy room (why was not traced). Not a reproducer. Those
earlier drivers were not kept; the committed one repeats the shape (calls now 8 KiB shorter) with `--per-shape 8`, no `--pulse`,
`--hard-mib 32 --drain-mib 32` on the plain trees.

**Drivers of the two earlier forced pairs** are only in the records: `evid-pulse30s/open_flush_mounted.py.first` and
`evid-pulse-1m/open_flush_mounted.py`.

### The 30 s-hold pair

In the first forced pair the hook's release went unnoticed (every thread was waiting, so none allocated) and each hold lasted a full
30 s. Both builds then ended writes in `EAGAIN` (admission; base 5 writers, fix 6) and `EIO` (base 4, fix 2); the base had 4 refused
drain copies, the fix 3 waits, all `rc=0`. Each of the fix's two `EIO` calls was a first 1047600- or 1047008-byte request of a 1 MiB
`write()`. About 30 ms before its `append-abandon` line the log has `inode-rpc: retry-stop type=71 ... reason=deadline` with 3 and 4 ms
elapsed (type 71 is `EFS_MSG_INODE_APPEND`; those lines do not name the file). By that reading an `O_APPEND` request that spent nearly
all of its 30 s in an earlier wait sends the append reservation with a few milliseconds left and answers `EIO`. Which wait it spent
the time in was not traced.

**Records.** node9900 NFS home (ORCD), `~/efs-artifacts/k170-20261124/openfix-20261128/` (528 files, 15 MiB), `SHA256SUMS` sha256
`7122d4f92b141e8a04aa7523a5329e9a0f115b4fc0d6c58e887ff5104e6e3f81`; no copy elsewhere. The run tree under `/tmp` was deleted.

**Not covered.** The deadline end of the new wait on a mount: every mounted `write-room-wait` line is `rc=0`, so its `EAGAIN` and
`EIO` answers are unit-level only. RDMA, direct I/O, six or nine members, more writers than FUSE workers, a sanitizer on the mounted
client, `fsync`, close, `fallocate` and `utimens` (unchanged, they still fail at once). (The deadline `EAGAIN` and the unit path
were seen on a mount later: [below](#late-append-reservation-what-the-file-holds-2026-11-28).)

## Review fixes: identity window, fsync and close (2026-11-27)

Verdict: **PASS at unit level (Mac and node9900) for items 1 and 2; mounted: NOTRUN for them (no read-back run shows an `fsync`
or close room wait). Item 3, [below](#late-append-reservation-what-the-file-holds-2026-11-28), is a FAIL.** Item: [K170](../k/K170.md). Branch `claude/k170-flush-wait` at `f53d0021c`, on devel `56c751ff9`;
not merged. A static review of `ea50763dd` required fix 1; items 2 and 3 extend its scope. The two sections above describe
`ea50763dd`, so their "`fsync`, close, `fallocate` and `utimens` still fail at once" is replaced by item 2; the function `efs_append_flush_report_write` and the line `write-room-wait` they name are now
`efs_append_flush_report` and `flush-room-wait caller=<entry>`, printed only with `EFS_DCACHE_TRACE`.

**1. Identity window.** An operation identity is one of 16 positions every mutation of the mount takes in order; none is issued
while the oldest unresolved one is 16 behind. `append_reserve_offset` held its identity across the room wait, so `create`,
`open`, `unlink`, `rename`, `link`, `setattr`, xattr, `flock` and other appends of the mount could wait until that `write()` ended.
Two routes, both closed for an identity no reserve was sent under:

- its own flush (`ebc4560f6`): ended before the wait; a fresh one is taken and probed afterwards.
- another appender's periodic publication of the same file (`5c23b1bc9`): that publication can now wait for room, and the
  appender waiting for it held an identity. It ends the identity before that wait and takes a fresh one, with no probe.
  With this change absent the new test admits 15 other identities and refuses the 16th.

An identity a reserve was sent under stays across both waits, to be replayed.

**2. `fsync`, close, `fallocate`, `utimensat` (`27cf53d92`).** All four reached the same flush outside the pressure scope. With
every drain copy slot held they returned, at once and with the data still dirty: `fsync` and `close` `EIO`, `fallocate` and
`utimensat` `ENOMEM`. All now wait like the `write()` paths, inside one deadline for all passes (the caller's, else 30 s from
the call, the bound the flush had).

| Call, no drain copy fits | While room comes back before the deadline | At the deadline | Data |
| --- | --- | --- | --- |
| `fsync`, `close` | 0 | `EIO` | stays dirty in the client, published by a later flush; not durable when the call returns |
| `fallocate` | continues | `EAGAIN` | size unchanged |
| `utimensat` (mtime) | continues | `EAGAIN` | times unchanged |

At that tree `ftruncate`/`truncate` flushed through `efs_dcache_flush_ino` directly (`efs_fuse_truncate_run`) and answered `ENOMEM`;
changed at `3ade5a654` ([Review of b8bf53488](#review-of-b8bf53488-truncate-no-sleeps-sanitizer-lists-2026-11-28)).

**Unit tests (Mac, macOS 27.2 arm64, tree `27cf53d92`).**

| Command | Result |
| --- | --- |
| `python3 tests/test_k170_open_flush.py` (36 modes; real identity window from `client/inode_rpc.c`) | pass; also with `EFS_TEST_SANITIZE=1` and `EFS_TEST_TSAN=1` (0 ThreadSanitizer warnings, after one race in the test's own bookkeeping was fixed) |
| the same on `66a9d3721` sources (base control, command above) | 27 modes fail |
| `python3 scripts/evidence/k170/open_flush_mutants.py` | 14 mutants, 0 not killed |
| `drain_scratch_mutants.py`, `replay_delta_mutants.py` | pass, 0 not killed |
| the 136 `tests/*.py` that name `efs_fuse` or `inode_rpc` | 128 pass; 8 NOTRUN on the Mac (5 need a Linux `libefs.a`, 2 take a case argument, 1 is Linux-only) |

## Late append reservation: what the file holds (2026-11-28)

Verdict: **FAIL, stored data: an `O_APPEND` `write()` that fails because its reservation went out at the end of its deadline leaves
NUL bytes in the file, on devel `56c751ff9` and on the fix `f53d0021c`.** Item: [K170](../k/K170.md); the fix is K171's (it owns the
reservation's deadline handling). Forced condition only (fault hook); natural load NOTRUN.

**What an application sees.** `write()` of 1,040,384 bytes on an `O_APPEND` descriptor returns -1 with `EIO` after 30.02 to 30.12 s,
no byte reported accepted. The file nevertheless grows: a run of NUL bytes of exactly 1,040,384 bytes sits at the offset the call's
data would have taken. One further 4 KiB append after the failure succeeds and lands after the run, so `st_size` is the accepted
length plus 1,040,384. A fresh mount, after unmounting, reads the same. A `write()` that returns -1 should leave size and content as
they were. In the stored file: a published hole; the failed call's bytes are not in it.

| Run | Source | Failed `write()` calls (16 writers) | `append-abandon ... retired=1` | Of those files, with that NUL run |
| --- | --- | --- | --- | --- |
| fix 1 | `f53d0021c` | append `EAGAIN` 4; mixed `EIO` 3, `EAGAIN` 1; sync `EIO` 4; unit `EAGAIN` 4 | 3 (mixed files) | not read back (this driver read append files only: all 4 as accepted) |
| fix 2 | `f53d0021c` | append `EIO` 3, `EAGAIN` 1; mixed `EIO` 1, `EAGAIN` 3; sync `EIO` 3, `EAGAIN` 1; unit `EAGAIN` 2 | 4 | 4 |
| fix 3 | `f53d0021c` | append `EIO` 4; mixed `EIO` 1, `EAGAIN` 3; sync `EIO` 3, `EAGAIN` 1; unit `EAGAIN` 4 | 4 | 4 |
| fix 4 | `f53d0021c` | append `EIO` 2, `EAGAIN` 2; mixed `EIO` 1, `EAGAIN` 3; sync `EIO` 4; unit `EAGAIN` 4 | 3 | 3 |
| base 1 | `56c751ff9` | append `EIO` 3, `EAGAIN` 1; mixed `EIO` 1, `EAGAIN` 3; sync `EIO` 4; unit `EAGAIN` 2, `ENOMEM` 1 | 3 | 3 |
| base 2 | `56c751ff9` | append `EIO` 2, `EAGAIN` 1, `EBUSY` 1; mixed `EIO` 1, `EAGAIN` 3; sync `EIO` 4; unit `EAGAIN` 1 | 1 | 1 |

Read back in fix 2 to 4 and base 1 to 2: 15 of 15 abandoned reservations left the run, and no other append or mixed file differs from
what its writer was told (size and SHA-256).

**Timing.** All 18 abandoned reservations (6 runs) were stopped by the deadline 1 to 25 ms after they were sent
(`inode-rpc: retry-stop type=71 ... reason=deadline ... elapsed_ms=`), and logged 34 to 205 ms after the hook released the buffers.
None of those files has a `flush-room-wait` line, so the 30 s were **not** spent in this change's room wait. Which wait it was is not
shown: the client logs nothing for such a file in that time (in fix 2 to 4, 9 of the 11 files last logged their idle publication
about 29 s before). `retired=1` is the server saying it turned an applied reservation into a hole.

**The room waits on a mount, by caller (fix runs 2 to 4; no wait line in 1 and 3).**

- `reserve`: `rc=0` twice; once `rc=-18` after 29,992 ms, where `write()` answered `EAGAIN` and the file is as accepted (the
  deadline end of the wait, not seen on a mount before).
- `unit` and `o_sync`: `rc=0` once each. `fsync`, close and the periodic publication (`burst`): no wait, NOTRUN.
- Base, the refusals this change waits for (`dcache-flush-fail stage=put rc=-2` on the failed file): one unit writer `ENOMEM`, three
  append or mixed writers `EIO` after 0.01 to 0.02 s. No fix run has either.

**Other `EIO` in these runs.**

- One in fix 3, no hole: write admission. Its own pressure flush sent a report with the deadline 17 ms away
  (`retry-stop type=67 ... reason=deadline`), and admission answered `EIO` at the deadline (`write-admission-fail entry=write_buf
  stage=buffer ... rc=-5`, `now_ms` equal to `deadline_ms`). `fuse_write_admit_run` turns every other flush result into `EIO`
  (`src/client/efs_fuse/write.c:164-167`). Nothing was accepted and the file is as accepted. Expected `EAGAIN`. The admission code and
  `fuse_pressure_flush` are unchanged from `56c751ff9`; not changed here.
- The three immediate base `EIO` above left their files as accepted. No append or mixed call of a fix run failed before 29.99 s.
- Sync shape (fix 14, base 8): each run's count equals its `efs-fuse fsync:` failure lines (the flush after the data was accepted,
  which answers `EIO`). These files were not read back.

**Runs.** node9900 (192 CPUs, 376 GiB, `/tmp` on md RAID), gcc 11.5.0, Python 3.9.25, libfuse from `/data1/efs/deps/libfuse`; one
client, three loopback members, TCP, `--quota 200G`; fault builds (`EFS_FAULTS=1`), trees and build commands as in
[the open-path runs](#open-path-fix-linux-and-mounted-runs-2026-11-28). Binaries (sha256 prefix): fix `efsd` `eb2eeb52`, `efs-fuse`
`a750c8ab`; base `efsd` `8304dee7`, `efs-fuse` `1463f9b7`. Warnings: 3 in each fault build. Driver
`scripts/evidence/k170/open_flush_mounted.py`: fix 1 with its `e929a67d7` version (sha256 `3eb056c5`), the others with `726414887`
(sha256 `59e11142`), copied into both trees. `--no-kick` leaves each hold of the drain buffers in place until a thread next allocates;
logged holds reached 32 to 34 s. In each fault tree (`--arm base` for the base):

```bash
timeout -k 15 600 python3 scripts/evidence/k170/open_flush_mounted.py run --tree TREE --arm fix --attempt 2 --out OUT --work /tmp/DIR --port-base 19100 --hard-mib 128 --drain-mib 32 --per-shape 4 --pulse 2 3 --no-kick --trace --readback
```

Checks: no driver error, unmount 0, all three members exit 0, no leftover process or mount. Raw logs, results and scripts (not in
Git): node9900 `~/efs-artifacts/k170-20261124/readback-20261128/`, 237 files, `SHA256SUMS` sha256
`b1f853c8930345e393c95410614352398965690ea523213761f56502555af809`. The run tree was deleted.

**Linux tests on `f53d0021c`** (node9900): 84 of 85 test files pass (`tests/test_k170*.py`, `test_k171*.py`, `test_*append*.py`,
`test_*write*.py`, `test_*pressure*.py`, `test_*opid*.py` and the files named in the earlier lists), and `mounted_selftest`.
`test_k170_open_flush.py` did not compile on Linux (`FALLOC_FL_KEEP_SIZE` defined twice), so its sanitizer runs and mutants failed
with it. After the test-only fix (`5d06f5f83`) the test passes plain, with `EFS_TEST_SANITIZE=1` and with `EFS_TEST_TSAN=1` (0
ThreadSanitizer warnings), and `open_flush_mutants.py` kills all 14.
The 8 files the Mac could not run (`test_create_retry_ack`, `test_create_retry_identity`, `test_namespace_bounds`,
`test_faults_env_ignored`, `test_put_drain`, `test_k150_collector`, `test_node_waiter_cut`, `test_k114_read_sites`) pass there too,
built at `295a61548` (same `src/`), the last two with every case in `tests/budgets.tsv`: 36 invocations, 0 failed. Logs: node9900
`~/efs-artifacts/k170-20261124/rest-20261128/`, `SHA256SUMS` sha256 `bbd863ea158e2b3511ca1ca0c6d49953018281542e8d9cd910938ec804bb7306`.

**Not checked:** whether the size covers the run when nothing is appended afterwards; which wait uses up the deadline; sync and unit
files; any hold shorter than 30 s; K171's branch.

## On K171 commit 3 (2026-11-28)

Verdict: **PASS for the K170 tests and the client unit tests (Mac and Linux) and for 13 mounted append and truncate runs
(Linux). The forced room wait and the late-reservation read-back on a mount of the merged tree: NOTRUN. Wave gate:
NOTRUN.** Item: [K170](../k/K170.md). `claude/k170-flush-wait` at `5a50447b4`: `666849e8d` merged with K171
commit 3 (`10056e673`, which contains devel `595b1266d`, protocol 7); `54b9bec4d` adds only the graph rebuild. K171 commit 3
had not landed; a changed head needs this merge again. Not merged into devel.

**What changed against the sections above.** K171 owns every wait in the append path and takes the operation identity just
before the send, without waiting for it. The two K170 changes of [Review fixes](#review-fixes-identity-window-fsync-and-close-2026-11-27)
item 1 (end the unsent identity before the room wait, `ebc4560f6`, and before another appender's publication, `5c23b1bc9`) are
dropped. K170 keeps the room wait (`efs_append_flush_report`, one deadline per call, `flush-room-wait caller=`) and the errno
of its callers. The wait for another appender's publication and for a unit's writers are K171's.

| Check | After the merge |
| --- | --- |
| `tests/test_k170_open_flush.py` | runs the merged code: queue-lock stripe, identity take, unit writers; real identity window. `admission` and `handoff` still require that creates on other files are admitted during the wait and that no identity is live; a sleep for an identity fails the test |
| `open_flush_mutants.py` | the two identity mutants now take the identity before the room wait or the publication wait again; 14 mutants, 0 not killed |
| `drain_scratch_mutants.py`, `replay_delta_mutants.py` | 37 and 27 mutants, 0 not killed (one `replay_delta` pattern follows K171's `report_replay_snapshot`) |
| `open_flush_probe.py` | removed (kept at `a19c30281`) |

**Mac** (macOS 27.2 arm64, Apple clang, tree of `5a50447b4`): of the 183 test files that read the changed sources, 171
exit 0, 10 of them printing `NOTRUN` or `SKIP` (no FUSE, or a Linux-only check). The other 12 (all pass on intel1, below)
need Linux, `libefs.a`, `efsd` or a case argument: `test_create_retry_fault`, `test_create_retry_ack`,
`test_create_retry_identity`, `test_faults_env_ignored`, `test_k114_read_sites`, `test_k150_collector`,
`test_k171_close_slow_put`, `test_k188_held_append`, `test_k38_shared_chunk_pressure`, `test_namespace_bounds`,
`test_node_waiter_cut`, `test_put_drain`. `test_k170_open_flush.py` also passes with `EFS_TEST_SANITIZE=1` and
`EFS_TEST_TSAN=1`. `make docs-check` and `tests/test_code_graph.py` pass.

**Linux** (intel1: 8 CPUs, 15 GiB, Rocky Linux 10.2, kernel 6.12.0-211.67.1.el10_2, gcc 14.3.1, Python 3.12.15, fuse3
3.16.2). Source: `git archive 54b9bec4d`; `make -j8 test-bins` in 40 s (`efsd` sha256 `8e2d67b8adce`, `efs-fuse`
`85088906da8a`); no compiler warning in `src/client`. From the `make -n test-all` commands, those whose `tests/budgets.tsv`
component is `client/*` or that name one of the 183 files above, leaving out those whose test imports a daemon harness; run
by the runner inside `scripts/make_test_summary.sh` at `EFS_TEST_JOBS=4`: **302 commands, FAIL 0, NOTRUN 0** (123 s).

- The selection missed 7 commands that start daemons through a script under `scripts/evidence`
  (`test_k122_same_chunk.py`, five modes; `test_k131_rename_open.py`; `test_k54_member2_unmount.py`). They ran, on
  loopback ports from `bind(0)` and not the 18700-18799 range given for this host, and passed; nothing was left running.
  `test_k131_rename_open.py` took 86.6 s against its 30 s budget (not investigated; other commands ran beside it).
- Not run: 47 of the 59 selected commands that import a daemon harness (the other 12 are in the mounted run below),
  `test_code_graph.py` (passes on the Mac) and `test_k128_writer_stall.py` (a reproducer run by hand).

**Mounted, intel1** (source `git archive d40653a32`, `src`, `include`, `tests` and `Makefile` as `54b9bec4d`; the fault
build `tests/faults/efsd` sha256 `4a167cf1e9ca`; loopback TCP; three members per run; one command at a time). **13 commands,
13 PASS, none NOTRUN; 5 to 36 s each; no daemon or mount left.** `test_k188_held_append.py` (`rewrite`, `cut`,
`open closed stale-cut lost relen held`), `test_k188_flush_after_truncate.py`, `test_k129_idle_appender.py`,
`test_k129_dead_appender.py`, `test_k137_shared_append.py`, `test_k137_foreign_hold.py`,
`test_k130_rewrite_after_span.py`, `test_k38_shared_chunk_pressure.py`, `test_k142_ordered_wait.py`,
`test_k185_read_truncate.py`, `test_k171_close_slow_put.py`. Daemon ports were 18708 to 18799 (39 picks): in the run tree
only, `free_port` of `tests/k33_daemons.py` was replaced by one that picks from this range.

| Run alone | 3 plain runs | `EFS_TEST_SANITIZE=1` | `EFS_TEST_TSAN=1` |
| --- | --- | --- | --- |
| `test_k170_open_flush.py` | pass, 4.0 s each | pass | pass, 0 warnings |
| `test_k170_drain_scratch.py` | pass, 1.4 s each | pass | pass, 0 warnings |
| `test_k170_replay_refusal.py` | pass, 0.4 s each | pass | does not build: gcc 14 `-Werror=tsan` on `atomic_thread_fence` in `bufpool.c`; with `CC="gcc -Wno-tsan"` pass, 0 warnings. The test is in neither list of `tests/sanitizer_check.sh` |
| `test_k171_append_identity.py` | pass, 1.5 to 1.6 s | pass | pass, 0 warnings |

The three K170 mutant scripts: 14, 37 and 27 mutants, 0 not killed. Reproduce on a Linux build host from the commit:
`EFS_TEST_JOBS=4 bash scripts/make_test_summary.sh` (all of `test-all`, a superset, daemon tests included), then each test
of the table with the variables named, then `python3 scripts/evidence/k170/open_flush_mutants.py`,
`drain_scratch_mutants.py` and `replay_delta_mutants.py`. Raw logs, outside Git, on the Mac under
`/Users/mike/git/efs/artifacts/k170-20261128-intel1/`: `out/` (40 files, `SHA256SUMS`
`0ed27cccd1b3c14a2c42377e00241da5e964f676cfbed195a61f775dd7195210`) and `live/out/` (the mounted run, 19 files,
`SHA256SUMS` `2a9dd8091b914fb8e3ffd8d33c6a66bde2eb1048c5f7b2210120e1bd6d26e743`); the run trees on intel1 were removed.

**Not run on the merged tree:** the mounted read-back of the late reservation and the forced room wait (both are of
`f53d0021c`), and a wave gate. K171's order does not by itself stop a reserve from being sent at the end of its deadline (from
reading).

## On devel af91becf4 (2026-11-28)

Verdict: **PASS for the client unit tests and every selected daemon test on intel1, ports confined. Wave gate: NOTRUN.** Item:
[K170](../k/K170.md). `claude/k170-flush-wait` at `b8bf53488`: devel `af91becf4` (wave 149) merged at `c059c9e5c`, the one
conflict the generated `diagnostics.md`; later commits add the graph and the runner. Not merged into devel.

**Runner.** `scripts/evidence/k170/intel1_run.sh` replaces the selection of the section above, which ran seven daemon tests as unit
tests on ports from `bind(0)`. `scripts/evidence/k170/port_confine.c` is preloaded into every test process: `bind()` of port 0 takes a free port of
18700 to 18799, any other port outside that range is refused with `EACCES`, and each bind is logged. `scripts/evidence/k170/intel1_subset.py` takes the
`make -n test-all` commands whose `tests/budgets.tsv` component is `client/*` or that name a listed test, and runs a command alone
when its script, a module it imports or a script it names reaches the daemon harness. The port log covers the processes that loaded
the library; a source port the kernel picks for a `connect()` is not confined. No selected script sets `LD_PRELOAD`.

| Check on intel1 | Result |
| --- | --- |
| unit commands, 4 at a time | 278, FAIL 0, NOTRUN 0 (48 s) |
| daemon commands and `test_k171_close_slow_put.py`, one at a time | 84, FAIL 0, NOTRUN 0 (1469 s); over budget: `test_k131_rename_open` 75.4 s of 30, `test_stop_progress` 38.2 of 20, `test_k102_removed_inode_flush` 25.2 of 25 |
| binds, unit / daemon / the six runs below | 8 / 667 / 108, all in 18700 to 18799, none refused; no `efsd` or `efs-fuse` bound in the unit pass |
| `test_k131_rename_open.py` alone, head, three runs | 75.5, 78.9, 79.1 s, all rc 0; 1-minute load before each 1.48, 6.71, 6.91 |
| the same, devel `af91becf4`, alternating with head | 77.9, 74.4, 78.8 s, all rc 0; load 5.79, 6.20, 7.01 |
| the four tests of the section above: 3 plain, ASan, TSan | pass, except `test_k170_replay_refusal.py` under TSan |
| three mutant scripts | 14, 37 and 27 mutants, 0 not killed |
| left behind | 0 daemons, 0 mounts |

**The 86.6 s of `test_k131_rename_open` is the host, not this change.** Alone it takes 74 to 79 s on intel1 on both trees, the first
head run at load 1.48; on the gate hosts it takes 20 to 32 s. Why intel1 is slower was not investigated. `test_stop_progress` and
`test_k102_removed_inode_flush` were over budget here with no devel arm in this run; see the next section.

**The TSan build failure.** gcc 14.3.1: `'atomic_thread_fence' is not supported with '-fsanitize=thread' [-Werror=tsan]`
(`src/client/bufpool.c:47` and `:143`, K153's fences); the test compiles with `-Werror`. With `-Wno-tsan` it passed from a TSan list
entry, and it passes the ASan entry as it is.

Binaries (sha256 prefix): head `efsd` `e927951c8f88`, `efs-fuse` `3b71f5f4eb0f`, fault `efsd` `a66809522e71`; devel `a80c53988df5`,
`b0b926c38f90`, `e53be8673f52`. `make -j8 test-bins`, 40 s each tree. Raw logs, outside Git, on the Mac:
`/Users/mike/git/efs/artifacts/k170-20261128-intel1/run-b8bf53488/`, `SHA256SUMS` sha256
`7d78c8a9ab2f8969050c375e6aa95b7a246006613e78c1ce388eef459739eb65`.

## Review of b8bf53488: truncate, no sleeps, sanitizer lists (2026-11-28)

Verdict: **PASS on intel1 and the Mac for the review fixes: client unit tests, selected daemon tests, the K170 tests under both
sanitizers and from both lists. Mounted run with a forced refusal in `truncate`: NOTRUN. Wave gate: NOTRUN.** Item: [K170](../k/K170.md). `claude/k170-flush-wait` at `3ade5a654` (devel `af91becf4`). The static review of
`b8bf53488` said merge with fixes; it found no wrong success, lost data or endless wait in the product code. Not merged into devel.

**1. `ftruncate()`, `truncate()`, `open(O_TRUNC)`.** `efs_fuse_truncate_run` now enters `efs_append_flush_report("truncate")`, the
entry of `fsync`, close, `fallocate` and `utimensat`, instead of calling `efs_dcache_flush_ino`.

| `ftruncate()` while the file has unpublished data and no drain copy fits | `b8bf53488` | `3ade5a654` |
| --- | --- | --- |
| room comes back within the call's 8 s | -1 `ENOMEM` at once | 0 |
| none by then | -1 `ENOMEM` at once | -1 `EAGAIN`, the file not cut, the data still dirty |
| a real allocation failure | `ENOMEM` | `ENOMEM` |

`EAGAIN` is no POSIX answer for `ftruncate()`; this path already gave it when its deadline had passed at entry. What else the shared
entry changes for a truncate (from reading, no test):

- It first waits for the inode's queued write-back jobs, and returns and clears their stored write error, if any; `fsync`, close and
  `utimensat` do the same through the same call. The `write()` that queued such a job has already been answered with its result.
- It takes the file's append stripe for the flush and REPORT, so it queues behind a publication on that stripe. If it does not get
  the stripe or the write-back jobs inside its 8 s, before any refusal, the answer is `EBUSY`; it ran beside such a publication
  before.
- `efs_client_truncate` then REPORTs again, outside the pressure scope: if the file has unpublished data again by then, a refused
  replay buffer there is still `ENOMEM`.

**2. Tests.** `test_k170_open_flush.py` has no sleep: its stubs wait on a condition variable (to the deadline where the stub models a
deadline wait), and its noise thread runs without one until stopped. New path `truncate` (release, deadline, malloc): on the
`b8bf53488` source `release` and `deadline` fail with `rc=-12`. A new mutant puts the old flush call back and is killed.
`test_truncate_admission.py` and `test_k167_truncate_estale.py` stub the new call. `test_k170_replay_refusal.py` builds with
`-Wno-tsan` on gcc and is in both lists of `tests/sanitizer_check.sh`.

**3. Known limit, not changed (K171 commit 4; from reading, not tested).** `src/client/efs_fuse/append.c:571-574`: a reservation that
was already sent and is kept for replay after a `BUSY` answer stays held through the room wait when `stage_enter` returns `AGAIN`.
Once 16 later identities are issued, identity admission closes for the whole mount, so creates, renames and other `O_APPEND` writes
can stall for up to about 30 s. The `write()` itself ends with `EIO` as before.

**Mac** (macOS 27.2 arm64, Apple clang, tree `3ade5a654`): of the 183 test files of the list below, 171 exit 0 (10 of them print
`NOTRUN` or `SKIP`) and the same 12 as above need Linux. `test_k170_open_flush.py` and `test_k170_replay_refusal.py`: three plain
runs each, `EFS_TEST_SANITIZE=1` and `EFS_TEST_TSAN=1` pass with no report; `open_flush_mutants.py` 15 mutants, 0 not killed.

**Linux** (intel1: 8 CPUs, 15 GiB, Rocky Linux 10.2, kernel 6.12.0-211.67.1.el10_2, gcc 14.3.1, Python 3.12.15, fuse3 3.16.2;
loopback TCP, three members per cluster, `tests/faults/efsd` where a test asks for it):

| Check on intel1 at `3ade5a654` (runner as above, same script run) | Result |
| --- | --- |
| unit commands, 4 at a time | 278, FAIL 0, NOTRUN 0 (48 s) |
| daemon commands and `test_k171_close_slow_put.py`, one at a time | 84, FAIL 0, NOTRUN 0 (1467 s); over budget: `test_k131_rename_open` 74.2 s of 30, `test_stop_progress` 30.0 of 20 |
| the four K170 and K171 tests: 3 plain, ASan, TSan | all pass |
| `test_k170_drain_scratch`, `test_k170_open_flush`, `test_k170_replay_refusal` from the lists (`EFS_SAN_ONLY`, each mode builds its tree) | TSan 3 run, 0 failed; ASan and UBSan 3 run, 0 failed |
| mutant scripts: open flush, drain scratch, replay delta | 15, 37 and 27 mutants, 0 not killed |
| binds, unit / daemon / alone | 8 / 665 / 221, all in 18700 to 18799, none refused |
| left behind | 0 daemons, 0 mounts; the run tree was removed |

Run alone, three times on each tree, head and devel `af91becf4` alternating (all rc 0):

| Test (budget) | head, s | devel, s | 1-minute load before the runs |
| --- | --- | --- | --- |
| `test_k131_rename_open` (30) | 73.6, 75.8, 74.7 | 76.1, 77.9, 75.5 | 1.42 to 7.76 |
| `test_k102_removed_inode_flush` (25) | 19.4, 19.8, 18.5 | 19.4, 19.2, 12.7 | 1.77 to 6.37 |
| `test_stop_progress` (20) | 33.9, 34.2, 34.0 | 34.1, 33.7, 33.7 | 1.45 to 8.62 |

`test_k131_rename_open` and `test_stop_progress` are over their budgets on intel1 on devel too, so the overruns are not this
change's. `test_k102_removed_inode_flush` is under its budget alone on both trees.

Binaries (sha256 prefix): head `efsd` `21cb680eb967`, `efs-fuse` `9aa702be362d`, fault `efsd` `5a1861ec1759`; devel as in the
section above. No compiler warning in `src/client`. Raw logs, outside Git, on the Mac:
`/Users/mike/git/efs/artifacts/k170-20261128-intel1/run-3ade5a654/`, `SHA256SUMS` sha256
`990b2c625954bdcf95abe2edc06311dbfe5c681417e1be0b84b87936810b0ff2`.

**Reproduce** (a Linux build host with FUSE; ports 18700 to 18799 free). From a checkout of the commit:

```bash
mkdir -p $HOME/efs-k170/head $HOME/efs-k170/devel && git archive 3ade5a654 | tar -x -C $HOME/efs-k170/head && git archive af91becf4 | tar -x -C $HOME/efs-k170/devel
```
```bash
{ git grep -l "efs_fuse\|inode_rpc" -- 'tests/*.py'; (cd tests && ls test_k170*.py test_k171*.py test_*append*.py test_*write*.py test_*pressure*.py test_*opid*.py test_wb_*.py | sed 's|^|tests/|'); } | sed 's/\.py$//' | grep '/test_' | sort -u > $HOME/efs-k170/related.txt
```
```bash
bash $HOME/efs-k170/head/scripts/evidence/k170/intel1_run.sh $HOME/efs-k170
```

Expected: both summaries `FAIL 0`, every logged bind in the range, `0 daemons, 0 mounts`. The script's deadlines are the runner's
and 600 to 900 s per command run alone. Remove `$HOME/efs-k170` afterwards. At `b8bf53488` the script ran only
`test_k131_rename_open` alone, and built the sanitizer list entry from a patched copy of the test.

**Not run:** a mounted run that forces a refusal into `truncate`, `fsync`, close or the periodic publication; the late-reservation
read-back on a merged tree; a gcc 11 build of the tests as changed here (gcc 14.3.1 and Apple clang only); a wave gate.

## On devel b530741b8: narrow rerun (2026-11-28)

**PASS** for what ran. Purpose: K170, rerun before the wave gate of only what the merge of devel `b530741b8` (wave 150) can touch.
Tested source `a1df014a0`: merge `7131513ba` (no conflict), the runner change `64c1ac7f2` and a graph rebuild; later commits change
this page and the graph only. intel1 and its configuration as in the section above.

| Check on intel1 at `a1df014a0` | Result |
| --- | --- |
| build (`make -j8 test-bins`) | 40 s, no compiler warning in `src/client` |
| unit commands (budget component `client/*`, the truncate tests, the K170 tests), 4 at a time | 250, FAIL 0, NOTRUN 0 (40 s) |
| truncate daemon commands, one at a time: `k114_false_cut truncate`, `k121_late_truncate` (4 modes), `k185_read_truncate`, `k188_flush_after_truncate`, `renamed_truncate_live` | 8, FAIL 0, NOTRUN 0 (112 s), none over budget |
| `test_k170_open_flush`, `test_k170_drain_scratch`, `test_k170_replay_refusal`, `test_k171_append_identity`: 3 plain, ASan, TSan | all pass |
| the three K170 entries from the sanitizer lists | TSan 3 run, 0 failed; ASan and UBSan 3 run, 0 failed |
| mutant scripts: open flush, drain scratch, replay delta | 15, 37 and 27 mutants, 0 not killed |
| `test_client_stop`, `test_client_processes`, `test_k177_stop_window` (changed by wave 150, catalogued `harness`; separate build) | all rc 0 |
| binds, unit / daemon (the three stop tests logged none) | 5 / 76, all in 18700 to 18799, none refused |
| left behind | 0 daemons, 0 mounts; the run trees were removed |

Binaries of the runner's build (sha256 prefix): `efsd` `1d831fa0573e`, `efs-fuse` `3bfa5abd81c1`, fault `efsd` `d12db8f08fb6`. Raw
logs, outside Git, on the Mac: `/Users/mike/git/efs/artifacts/k170-20261128-intel1/run-a1df014a0/` (the stop tests under `stop/`),
`SHA256SUMS` sha256 `74ee1a94395cff42e2b5af7c40f741319af5442e4a489ffdfc30fd36857534f7`.

**Reproduce**, from a checkout of the commit on a host as above (without a `devel` tree the script builds the head only;
`K170_DAEMON` keeps the daemon commands that match it):

```bash
mkdir -p $HOME/efs-k170/head && git archive a1df014a0 | tar -x -C $HOME/efs-k170/head
```
```bash
(cd $HOME/efs-k170/head && ls tests/test_k170*.py tests/test_*trunc*.py | sed 's/\.py$//' | sort -u) > $HOME/efs-k170/related.txt
```
```bash
K170_DAEMON=trunc bash $HOME/efs-k170/head/scripts/evidence/k170/intel1_run.sh $HOME/efs-k170
```
```bash
(cd $HOME/efs-k170/head && for t in client_stop client_processes k177_stop_window; do timeout 600 python3 tests/test_$t.py || echo "FAIL $t"; done)
```

Expected: both summaries `FAIL 0`, no `FAIL` line, every logged bind in the range. The last command ran here under the same
`port_confine.so` preload. Remove `$HOME/efs-k170` afterwards.

**Not run on this tree:** the other daemon tests (`test_k171_close_slow_put`, `test_stop_progress` and `test_k131_rename_open` among
them), the Mac run, a gcc 11 build, a mounted run that forces a refusal, the late-reservation read-back, and a wave gate.

## Row text proposed (for the coordinator)

[K170.md](../k/K170.md) is edited on `claude/k170-ior`; State and "Blocks alpha" are unchanged. These lines are in files this session
does not edit.

- `docs/status/known-errors.md` (as of devel `e47017cc7`), K170 candidate line, "Why" cell: replace "The fix is on devel." with "Most
  of the fix is on devel; a `write()` that first has to publish pending data can still fail at once (`ENOMEM` for two paths in a unit
  probe with storage and publishing stubbed, built on the Mac only; `EIO` for two, read from the code)." "What decides" cell: "Checked
  Nov 27: such a path is left, also with K171 `176d6b2c7`, so the row stays open until its own fix."
- `docs/status/README.md`: "K170 on devel `0fc2c0748`: OPEN, a flush inside `write()` still fails at once (ENOMEM in a unit probe); the 48-pair
  ior run was not a reproducer (old build 2 of 48, devel 0 of 48). Probe on the Mac with storage and publishing stubbed, two of four
  paths read from the code; K171 `176d6b2c7` does not close it."
- `docs/status/known-errors.md`, K170 line, when `claude/k170-flush-wait` lands: "Why" cell: "`write()`, `fsync()`, `close()`,
  `fallocate()`, `utimensat()`, `ftruncate()` and `truncate()` that publish first now wait for cache room inside their deadline
  (`fsync` and close still answer `EIO` when it ends with no room, the data kept dirty; truncate answers `EAGAIN`, uncut). An `O_APPEND` `write()` whose
  reservation goes out at the end of its deadline answers `EIO` and leaves NUL bytes of its length in the file (devel too)." "What
  decides" cell: "A mounted run that reaches the unit, periodic, `fsync` and close waits, and the late-reservation fix (K171)."
- Row text for the late reservation (stored data; whether it blocks alpha is the coordinator's call): "An `O_APPEND` `write()` that
  sends its append reservation with milliseconds of its deadline left returns `EIO`, and the file keeps a run of NUL bytes of the
  call's length at its offset (a later append lands after it). Shown on devel `56c751ff9` (4 of 4 late reservations read back) and on
  `f53d0021c` (11 of 11), node9900, every drain buffer held 30 s by the fault hook."
- Row text for the admission `EIO` (K171 or K176 line): "A `write()` whose admission flush is cut by the write's own deadline answers
  `EIO` instead of `EAGAIN`; nothing is accepted. Seen once, same runs; the code is devel's."
- `docs/status/README.md`, when `claude/k170-flush-wait` lands (replaces the K170 line above): "K170: calls that publish first now
  wait for cache room inside their deadline (truncate included); unit PASS (Mac, Linux), mounted with a forced refusal PASS for the
  append reservation only, before the merge onto K171 commit 3. A late append reservation answers `EIO` and leaves a NUL run in the file, on devel too (forced, node9900)."
- Known limit for the K170 row or K171 commit 4 (from reading): a sent append reservation kept for replay is held through the room
  wait, and 16 later identities close identity admission for the mount for up to about 30 s ([item 3](#review-of-b8bf53488-truncate-no-sleeps-sanitizer-lists-2026-11-28)).
- A lone writer whose own REPORT is the only thing that can free memory waits to its deadline (replay progress is not counted as
  published); the wait is to be redesigned under D64 with K171.
- When `claude/k170-flush-wait` lands, `docs/status/k/K170.md` "Owed": replace "Wait in the flush inside `write()`
  (`open_flush_probe.py` fails, also on K171 `176d6b2c7`)" with "Wait in the flush inside `write()` built (`tests/test_k170_open_flush.py`; mounted, forced: reservation shown, unit and
  periodic, `fsync`, close and truncate not); late append reservation `EIO` with a NUL run in the file"; the probe
  is removed, kept at `a19c30281`.

## Not checked

- (Shown by test on Nov 27: [State on devel](#state-on-devel-0fc2c0748-2026-11-27).) `fuse_unit_begin` (`src/client/efs_fuse/write.c:228-243`) flushes with `efs_dcache_flush_ino` / `efs_append_flush_report` when a write
  would join too many publication units; that flush is the foreground one and can return the same drain NOMEM, which maps to
  an errno at once. Not changed, listed as owed with close and fsync. (On `claude/k170-flush-wait` it waits, as do close and
  fsync: [Review fixes](#review-fixes-identity-window-fsync-and-close-2026-11-27). Its `append_held` branch,
  `write.c:251-256` at `3ade5a654`, would still hand `ENOMEM` to a writer; it is unreachable, since both callers pass 0. K171's
  function, not changed.)
- Can a real malloc failure be told from scratch exhaustion? Yes, in the cases that matter. The counter counts only drain allocations (copies and parity,
  `t_drain` set) that the budget refused; a `malloc` returning NULL (slab or heap path) is not counted, and neither is a writer's, reader's or prefetch refusal
  by another thread. A persistent real allocation failure therefore still returns ENOMEM at once (modes `malloc`, `mask`: the malloc failure with another
  thread's writer refused by the budget during the flush; mutants for each of the three exclusions). What stays: the counter is pool-wide among
  drain threads (writer, reader and prefetch refusals are excluded), so a real malloc failure in one drain's flush during which a different drain is refused scratch is read as scratch exhaustion; that drain waits
  (up to the deadline, EAGAIN) and the next write meets the failure again without the other drain's refusal, and gets ENOMEM. The window needs both at once.
- The failing 16-task devel run was not traced; the cause is shown at 32 tasks (trace) and by the test, and the 16-task failure printed the same
  `write-admission-fail ... rc=-12` shape. Natural failure is intermittent: 16 tasks failed 1 of 8 on devel, 32 tasks 1 of 3 on node9900
  and 1 of 1 on fstor007; 5 fixed runs at 32 and 7 at 16 are too few to put a bound on the fixed rate, only to show no failure.
- The same refusal can end a foreground `efs_dcache_flush_ino` (`dcache_flush_ino_pass(ino, 0)`). On `claude/k170-flush-wait`
  `fsync`, close, `fallocate`, `utimens` and, since `3ade5a654`, truncate wait around it.
- A wake for scratch is one broadcast per freed chunk to every waiter that asked; with many waiters that is more wakeups than a single
  event. Not measured separately: CPU per MiB under pressure was not re-measured against K153's figures (throughput is unchanged within
  noise; client CPU was not sampled).
- The process-wide `g_puts_done` is read before and after a pass: under a busy CPU another writer's PUT can move it during this writer's pass, so a pass
  that published nothing is classified as published and retried at once (costs one more flush, bounded by the deadline); the reverse cannot happen.
- `idle` is cleared per write (the waiter is memset at `efs_buf_pressure_begin`); one write gets at most 2 flushes and 1 wait without a foreign event.
- RDMA, direct I/O, six or nine members and the hard-write and read phases were not run for this change; the mutual interaction with K165
  and K150 branches (other files) was not built.
- `scripts/evidence/enomem-admission/test_discriminator.py` and `scripts/evidence/enomem-branches/run.py` fail on gcc 11 devel without
  `-Wno-misleading-indentation` (a stub in `run.py`); with it they pass with the new code. The capture of ENOMEM in the full client is still NOTRUN, as that
  workstream says.
- `tests/test_concurrent_create_observer.py` and `tests/test_make_test_recipe.py` fail on devel for the reasons above; not changed.
