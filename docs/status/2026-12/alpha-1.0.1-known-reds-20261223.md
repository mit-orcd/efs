# 1.0.1: known reds and NOTRUN at `claude/final-join-pair` `cfae126f87` (Dec 23)

Read from the gates' pages, rows and test sources; the full sanitizer lists and `test-long` were run for this page. For the
[freeze page](alpha-1.0.1-freeze-20261223.md)'s rule that every red and NOTRUN is named before the gate starts.
A red that is not on this page, or has a different text or cause, is new: stop and give it a row.

## What has been run at this head

- `make -i test`: 904 commands, no ignored line, exit 0 (K497's session).
- The full ASan and TSan lists on `cfae126f87` itself (fstor007, logs `~/orcd/scratch/efs/tl101/asan.log` and
  `tsan.log`): ASan 160 run, 0 failed; TSan 152 run, 151 pass, `tsan_tsd_destructor` NOTRUN. `d4_progress` and
  `k106_accept_starved` passed in that run; they stay listed below because they are intermittent.
- The K465/K470 pair's own lists on `200da8c1cf`, without K497: ASan 160 run, 0 failed; TSan 152 run, 150 pass,
  `tsan_tsd_destructor` NOTRUN, `d4_progress` 1 report.
- `tests/test_k518_lock_window.py` is in no sanitizer list and starts threads: run by hand under TSan on a copy of
  `cfae126f87` (fcstor006, x86_64), pass, 0 reports.
- `make test-long` on `cfae126f87`, node9900, 8 jobs (`scripts/make_test_summary.sh`, which runs each command of the
  target and records every failure; no `(ignored)` lines): 310 commands, 3 failed, 8 NOTRUN, 1 over budget. Below.

With K387 joined (`claude/k387-on-join` `17d871b6db` = `coord/land-join` `bddc186cca` + `9950636de9`, fstor007): `make -i
test` exit 0, no ignored line; `k106_accept_starved` under TSan 10 of 10, so it is no longer a named red.

## `make -i test`

No red on `cfae126f87`. Two stay listed because they are intermittent and nothing landed or landing ends them.

| Test | Exact failing text | Cause | Row | How often seen | Gate reader |
| --- | --- | --- | --- | --- | --- |
| `test_node_probe_exchange.py short_read` | `a short read probes a member marked mute before it fails` (assertion) | product race: a silent member answers between the two looks of a short `read()`; `EIO` once, the next `read()` returns the bytes | [K525](../k/K525.md) | 1 of 1 on a K387 build; alone 0 of 340 (both trees); with a 100 ms delay 5 of 5, also without K387 | named; rerun alone and count. Any other assertion of this file is new |
| `test_telemetry` | `tests/test_telemetry.c:183: ... seen == 200' failed`, abort | the reporter thread does not run for more than about 2 ms while the test sends 8 events per ms into 16 reserved slots; the test asserts more than the code promises. Reproduced with a 20 ms pause in the reporter, 5 of 5 at this assertion | K534 (1.2, test; reaches `devel` with the next docs wave) | 1 of 1 once on K398's base; 0 of 1 on its head; once before | named if the output has a line `telemetry: overflow=`; without that line it is new |

## Sanitizer lists

| Test (list) | Exact failing text | Cause | Row | How often seen | Gate reader |
| --- | --- | --- | --- | --- | --- |
| `tsan_tsd_destructor` (TSan) | `FAIL tsan_tsd_destructor: test rc=3, entry reported NOTRUN (0s)`; `NOTRUN: this toolchain does not show the case (no report without the suppression, rc=0)` | the toolchain gives no report to suppress | none; named on the freeze page | every TSan list on the fcstor and fstor007 toolchain | the list says `VERDICT: FAIL`; with only this entry it is a pass with one NOTRUN |
| `d4_progress` (TSan) | `WARNING: ThreadSanitizer: data race`: read in `query_page_capture` against the atomic write in `host_query_thread` (thread `efsd-query`), one or two reports | server data race; no wrong result seen | [K513](../k/K513.md), 1.2, does not block | `devel` 1 of 1 once, 0 of 3 alternating; K508 head 1 of 4; 0 of 1 on a later `devel`-based full list; pair's full list 1 report; 0 of 1 on the `cfae126f87` full list | named if every report is this pair, one or two (no repeats needed); any other pair is new |

## `test-long` (run at `cfae126f87`, node9900; repeats alone beside `devel` `fc7ac42ce`)

| Test | Exact text | Cause | Row | How often seen | Gate reader |
| --- | --- | --- | --- | --- | --- |
| `test_k432_k425_mounted.py race 20` | `want one mounted and one refused: alive [], dead rc [1, 0]` (one rc 1 and one rc 0), and the refused start's line `cannot establish safe-stop control channel` | by source, order not in the logs: of two mounts started at once, the refused one unmounts by path and takes the other's mount; each red left one dead mount (`Transport endpoint is not connected`) | K535 | `cfae126f87` 3 of 7 runs, `devel` 1 of 3; rounds 5 to 9 | named if one rc 1 and one rc 0 and the start with rc 1 said `cannot establish safe-stop control channel` (the test prints that line from each start's whole output, `refusal a (rc 1): ...`). Without the line, or with any other outcome, it is new |
| `test_k211_turn_content.py` | `('past', 'bad file', ...)`: bytes of B short in the appended file, sometimes `A's bytes at N differ` | a `write()` beside another mount's append is not atomic | [K388](../k/K388.md), 1.2 (freeze page: a limit of 1.0 too) | 4 of 4 on `cfae126f87`, 3 of 3 on `devel` | named known red |
| `test_k236_cross_mount.py --concurrent-shared-writes` | `PermissionError: [Errno 1] Operation not permitted` | host: node9900 has `ptrace_scope=2` | none (host) | 1 of 1 on node9900; passes on fstor007 | run it on a host with `ptrace_scope=0` |

Not run on node9900, then run where they can:

| Line on node9900 | Reason | Result elsewhere |
| --- | --- | --- |
| `K252 mounted: NOTRUN (plain build: ...)`, `K249: NOTRUN (driver exit 77); not a pass` | need `EFS_FAULTS=1` | pass, fault tree on node9900 (K249 needs `EFS_GIT_ID` in an unpacked tree) |
| `NOTRUN idle_requests: strace could not count: ...` | `ptrace_scope=2` | pass, fstor007 |
| `NOTRUN: ... host refuses LeakSanitizer thread attachment` (`test_raft_ack_window.py`, `test_stage_evict_lru.py`) | `ptrace_scope=2` | pass, fstor007 |
| `leak gate: real-memcheck fixtures NOTRUN (valgrind missing on this host)` | host package | pass, fstor007 |
| `sanitizer gate: real fixtures NOTRUN for asan` | compiler cannot run it there | pass, fstor007 |
| `SKIP tests/test_faults_env_ignored.py` (under the fault-build unit runner) | plain-build behaviour | it is run by the plain build |

Over budget, not a failure: `test_k398_six_member.py` 22.4 s against 15 s.

`test_k208_shrink_beside_fsync` and `test_k106_flock_guards`: not gate tests, run by hand. In an earlier sweep the first
failed with "the cell tested nothing" and arm 3 of the second with `UNMOUNT FAILED` (the test's own holder), head and base.

## NOTRUN and SKIP lines of `make -i test`

| Line | Reason | Gate reader |
| --- | --- | --- |
| `NOTRUN: cluster stop/remount scripts: <home>/git/cluster is absent (EFS_CLUSTER_SCRIPTS)` | the host has no cluster scripts | named on the freeze page |
| `NOTRUN: RDMA Memcheck gate: valgrind/memcheck.h is not installed` | host package | named on the freeze page |
| `PASS test_qualify_rdma_live (RDMA hardware runs NOTRUN here)` | the hardware arm is a separate run | pass; hardware is gate parts 5 and 9 |
| `SKIP: efs-build.sh needs a Git checkout (this tree has no .git)` | tree unpacked with `git archive` | accept, or run from a checkout |
| `excluded: tests/test_u1_flush_direct_mounted.py: ...` | needs a fault-enabled client and an approved run | stays NOTRUN |
| `NOTRUN: host did not materialize THP negative; fixed small-page proof still ran` (`test_sparse_metadata.py`) | host gave no huge page | accept; host dependent |

## Cell arms not run on the row gates (for gate parts 5 to 7)

| Arm | Reason | Row |
| --- | --- | --- |
| 12 x 8 load pairs over RDMA | no RDMA host free on its own | [K465](../k/K465.md) |
| late join, live RDMA half | needs RDMA hardware | [K398](../k/K398.md) |
| `test_k236_cross_mount.py --concurrent-shared-writes` | `ptrace_scope=2` on node9900 | none (host) |
| `K106_TRUNC=1` (frozen member with `truncate()`, part 6) | the arm (`ae5a02d6d`) is not in `cfae126f87` | [K510](../k/K510.md) |
| K472 `open()` arms | the state was not reached | K474 gate |

## Taken off this page

- `k106_accept_starved` under TSan (`fsync()` `EIO`, the member at its accept limit, [K106](../k/K106.md)): with
  [K387](../k/K387.md) in, 10 of 10 passed on `17d871b6db`. **Corrected Dec 24:** K387 does not cover it. It went red under ASan
  on `355ecfd277` (fcstor004, another gate beside it) with the known text. K387 changes a dial that is closed or reset; here all three
  members leave the dial unanswered. Six requests on held connections to member 3 also got no answer for 5 s, unexplained. It counts as
  blocking until that is explained; ten runs on a host alone are next.
- `test_member_view`: port collision in the test, repaired by `9d8ef17df5` (in `cfae126f87`).
- `test_k410_setattr_busy.py`, `test_k518_lock_window.py` not compiling (`LL_REPLACED`): repaired by `1453a62dce` (in).
- `k36_recovery` under TSan ("node 3 did not refuse one"): seen only with K387's client; K387's landing changes the
  test to wait for the restarted member (0 of 20). The behaviour it showed stays a named limit, [K524](../k/K524.md).
- K508 fix arm, one `pwrite()` `EIO`: answered on `docs/status/2026-12/k508-fix-20261223.md` at that head: one member stopped and one full
  leaves no quorum. Not a gate test.
- `k201_ordered_size` LeakSanitizer: a leak in the test harness, seen only in a by-hand ASan run; not on a gate list.
  Its repair (`25b5b751d2`) is not in `cfae126f87`.

## Not in this head

K485 step 1, K491 and K501 are not in `cfae126f87`; K387 is joined as above (its named limit is [K524](../k/K524.md)). Add their reds and NOTRUN lines when each lands.
