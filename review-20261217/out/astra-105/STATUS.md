| Row | State | Test commit | Change commit | Gain measured | Tests run and result | Left on hosts (full paths) |
| --- | --- | --- | --- | --- | --- | --- |
| K646 | dropped by the 5 % rule | — | — | — | 8 windows, at most 0.083% attributed CPU per process | See paths below |
| K279 | stopped | — | — | — | 8 windows, removable wake cost unresolved | See paths below |
| K321 | NOTRUN | — | — | — | Zero successful chunks in each of three attempts | See paths below |
| K300 | not reproduced | — | — | — | 42/42 target cases PASS, 0 timeouts on m0–m6 | See paths below |
| K424 | NOTRUN | — | — | — | `v1.0.3-alpha` absent at the final check | None |

## Waiting for Mike

None.

## Declined or skipped steps

- K646 and K279 used one-vector 64 KiB `O_DIRECT` positional reads. Buffered `read(2)` was not measured.
- K279 stopped. CPU and context-switch samples could not separate necessary wakes from avoidable work or fully attribute off-CPU wait time. Additional offline analysis of the local recordings for K279 and K646 was declined with HTTP 409 on all four hosts. No retry. The files were local to those hosts.
- K321 NOTRUN. On fcstor004, `./efs-bench 172.16.223.61:24381 --time 9 --workers N`, once each with N = 1, 8 and 32 on stock RDMA, reported segmented setup failures and exited unsuccessfully. The final `BENCH_OK` labels accompanied zero bytes, zero successful chunks and 39,860,231 / 18,891,282 / 17,593,410 failed chunks respectively. No requested cohort was established. The counter share at 32 connections is unknown. No second workload was substituted. A search of `docs/status/k` found K419 (closed, declaration hypothesis) and K094 (forwarded proof deadline). Neither establishes the cause here. No new row opened.
- K300 had no timeout to repair. K424 NOTRUN because the prerequisite tag was absent. No merge or read-path change.
- No speed row met the criterion for a new test and implementation. Branch hardware transport units, x86 ORCD TSan and ASan gates, mounted branch checks over TCP and RDMA, before/after timings, combined gain and the 3% small-operation comparison are NOTRUN because there was no speed candidate. The baseline suite covered RDMA only.

## Commits on astra/105 in order

Base `v1.0.2-alpha` at `4cdd730c418fd956f6159bcb3577854b9510a452`. Step 0 uses the base tree alone. The two K588 picks are prerequisites shared with 1.0.4 and excluded from baseline measurements.

1. `592e44ccdacb918100b1d13fc640571aa86acecc` from `429188918b`. Includes the original evidence page and test registrations. Makefile and tests/budgets.tsv merged cleanly.
2. `1c41b72e0fa56c40d2ca5d1f40730dbfc444c0cb` from `300a1b15e3`. Its test depended on intervening test edits at `7447f8c863`. Resolved the conflict with the complete `tests/test_k588_pend_wakeup.py` from `300a1b15e3` and verified an exact match. No third pick. The net product diff moves the existing fence before the tail load in `pend_push`.

Worktree `/Users/mike/Documents/Codex/2026-12-29/new-chat/work/astra-105`. Read K588 and all five requested rows including the later K279 and K424 notes on devel.

## Stock build and host accounting

- fcstor008 returned HTTP 200 for build access. `send-src.sh 4cdd730c418fd956f6159bcb3577854b9510a452` found the existing `src/4cdd730c418f-tree`. No source sent. Released with HTTP 200.
- fcstor005 returned HTTP 200 for build access while fcstor003 was in use. In screen `astra105-stock-build`, verified Git tree `e10c8c7842f58dc4f07fa0675945b263d2523517`, built the unmodified tag, checked both version strings, private libfuse 3.18.3, active mlx5_2 and access to /dev/fuse. Build exited 0. Released with HTTP 200.
- Retained on fcstor005, shared source and build `/home/erbmi1/efs/src/4cdd730c418f-astra105`, local logs `/tmp/efs/logs/4cdd730c418f/astra105-stock-build`. No daemon or mount started in preparation.

## Results and checks

- `python3 tests/test_k588_pend_wakeup.py` PASS on the local branch. The scheduled wake in the model was observed. `git diff --check v1.0.2-alpha HEAD` PASS.
- `sh scripts/rebuild-code-graph.sh` PASS with five partial parses and 149 files without symbols. The graph is navigation evidence only. `python3 tests/test_code_graph.py` PASS (15 tests) and `make docs-check` PASS. Worktree clean. No push or merge into main or devel.
- `make test-rdma-message` PASS on the local branch, including the shared reservation limit, malformed segments, direct placement, alignment and credits.
- Local `python3 tests/<file>` PASS once each for `test_rdma_reply_budget.py`, `test_rdma_progress_ready.py`, `test_rdma_arena.py`, `test_rdma_gid.py`, `test_rdma_handoff.py`, `test_rdma_registry_probe.py`, `test_rdma_fork_poller.py`, `test_rdma_setup_reentry.py`, `test_rdma_handler_alignment.py` and `test_k594_send_copy.py`. K594 exercised a mock device with local ASan and TSan. The registry probe covered its parser and source checks only.
- Step 0 host runs complete. HTTP 200 exclusive performance holds for fcstor007, fcstor008, fcstor009 and fcstor004. One `astra105-step0` screen per host. K646 and K279 recorded all eight call windows. K300 ran three times. All seven clients revoked their sessions and exited 0. Three servers exited 0. All four performance holds released with HTTP 200. The final tracker check found no holds for `astra-105`.

See [Step 0](step0.md) for the stock measurements, per-process shares, instrumentation limits, commands and suggested row text.

## Paths left on ORCD

| Host | Contents | Full paths |
| --- | --- | --- |
| fcstor005 | Stock build and build log | `/home/erbmi1/efs/src/4cdd730c418f-astra105` (shared), `/tmp/efs/logs/4cdd730c418f/astra105-stock-build` |
| fcstor007 | Member 1, logs and run coordination | `/data1/09/astra105-step0`, `/tmp/efs/logs/4cdd730c418f/astra105-step0`, `/home/erbmi1/efs/src/4cdd730c418f-astra105/astra105-step0` (shared) |
| fcstor008 | Member 2 and logs | `/data1/09/astra105-step0`, `/tmp/efs/logs/4cdd730c418f/astra105-step0` |
| fcstor009 | Member 3 and logs | `/data1/09/astra105-step0`, `/tmp/efs/logs/4cdd730c418f/astra105-step0` |
| fcstor004 | Mount root and logs | `/tmp/efs/mounts/astra105-step0`, `/tmp/efs/logs/4cdd730c418f/astra105-step0` |

The seven retained mount directories on fcstor004 are `/tmp/efs/mounts/astra105-step0/m0`, `/tmp/efs/mounts/astra105-step0/m1`, `/tmp/efs/mounts/astra105-step0/m2`, `/tmp/efs/mounts/astra105-step0/m3`, `/tmp/efs/mounts/astra105-step0/m4`, `/tmp/efs/mounts/astra105-step0/m5`, `/tmp/efs/mounts/astra105-step0/m6`. All are unmounted. No run directory was removed.

## Release assessment

The branch contains only the two requested K588 prerequisites shared with 1.0.4. There is no measured 1.0.5 speed gain or release candidate. On stock 1.0.2 with three physical RDMA servers and one client, K646 fell below the measured threshold and K300 did not reproduce. K279 lacked an isolated saving, K321 never reached the required load and K424 lacked its prerequisite tag. Branch hardware validation, x86 sanitizer gates, the TCP comparison and the 3% regression check remain untested.
