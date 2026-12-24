# Joint gate of the second merge group (Dec 23)

Verdict: **every item ran.** One red, a test-harness clash, repaired by the test-only head `2ef293559e62`. One NOTRUN inside item 6 (K472 `open()`). Item 4: torn reads on both trees (head 3 of 30, base 2 of 30).

Head `dce4e254f` (K472 `ee90463b1`, K462 `bed0ec5a4`, K410 `95c5e429d`, K396 part 2 `087e595f0`, K106 quota `d74adedd5`), branch `claude/trial-second-20261223`; base `afccb6613`. New head `2ef293559e62`: differs from `dce4e254f` only in `tests/delegation_attr_wake.py` (two lines). ORCD x86_64, gcc 11.5.0, `CFLAGS = -O3 -g -fno-omit-frame-pointer -march=native -mtune=native`, `git archive` trees, tcp on loopback, stores on the host's data volume.

| Item | Where | Result |
|---|---|---|
| 1. `make -i test`, two alternating rounds | fcstor005, `lane.sh test` | **One difference, both head rounds:** `test_k171_progress.py`, "FAIL: the signalled open() spins or never looks again" (`Makefile:305 test-report-pressure ... (ignored)`). Base: 872 commands, 0 ignored, 0 aborted. Head: 875 (3 added, all new tests), 1 ignored, 0 aborted. NOTRUN on both: `test_cluster_stop.py`, `test_rdma_memcheck.py` |
| 2. TSan, full list, head | fcstor006, `lane.sh san` | 142 run: `k171_progress` FAIL (same line), `tsan_tsd_destructor` NOTRUN (this toolchain does not show the case) |
| 2. ASan, full list, head | fcstor006 | 150 run: `k171_progress` FAIL (same line), no other |
| `k171_progress` on `2ef293559e62` | fcstor006 | PASS plain, TSan, ASan |
| 3. `live_gate.sh` (`ffe80e78e`, with its `test_k262_stale_read.py`) | fstor007, `live.sh` | 13/13 PASS on head and on base |
| 4. K262, 30 runs a tree, alternating (`2ef293559e62` / base), built fresh | fcstor006 shared, tcp, `k262.sh` | **head 3 of 30 runs with one torn read** (runs 16, 23, 26), **base 2 of 30** (runs 1, 12); no other check failed, no NOTRUN. Reads per run 6506-10463 head, 6056-11086 base; load 8.7-18.9 |
| 5. 12 mounts x 8 writers, default connection limit, five alternating pairs, built fresh | fcstor004 alone, RDMA `mlx5_0` (Ethernet, 25 Gb/s), `load.sh` | Both trees, all ten runs: 12 mounts and 96 writers ran (every mount log: `rdma on mlx5_0`), 0 failed calls, 0 refused mounts, 0 marked down, 96 of 96 files read back, 0 bad at the late read. Slowest call per run, s (all but 0.11 ones are `fsync()`): head 0.13, 0.11, 0.61, 0.50, 0.58; base 0.70, 0.12, 0.11, 0.68, 0.10 |
| 6. K410 mounted cell, joint head | node9900, `cells.sh` | As expected: refused `utimens()`/`chmod()` `EIO` at 30.4 s, attributes unchanged; refused 70 s beside a writer returns 0 at 70.6 s; `kill -9` returns in 0.56/0.61 s; handled `SIGUSR1` keeps waiting |
| 6. K472 mounted cell, joint head | node9900, `cells.sh` | `stat()` PASS (0 `EINTR` in 2063, 1779, 1697 waited calls); `open()` **NOTRUN** (no `open()` had to wait), so the cell is NOTRUN, as on [K472](../k/K472.md) before |

## K262 counted: the window shared with another run

K474's rate runs ran on fcstor006 by mistake at about 03:38 to 03:42 host time. Pairs 23 to 30 end in that window (by log file time): 8 runs of each tree, so no pair was repeated. Torn reads inside it: head runs 23 and 26, base none. Logs of the five runs, with the daemons' logs: `logs/k262/`.

## The red

Devel's `c1063e99d` (K301) made the attr-wake harness honour `p->retry_at` only while `timer_on` is set; K472's parked-`open()` cases never set it, so the signalled `open()` took 0 steps. Not product code. `2ef293559e62` adds `SET(timer_on, 1)` before both `park_open()` calls.

Does the harness still catch the fault with the timer on (scratch copy of `2ef293559`, `revert_open.py`, one case at a time)?

| Change to `delegation.c` | `signal-open` | `kill-open` | `signal-kill-open` |
|---|---|---|---|
| none | pass | pass | pass |
| `open()` part of `23341918c` reversed | red, "a handled signal ended a parked open()" | **pass** | red, same |
| only `p->retry_at = 0` removed from `open_interrupted` | not run | red, "a killed open() stayed parked" | red, same |

`kill-open` kills before the only interrupt, so the old code passes it too: it is not a red case for the old fault.

## Live tests the live gate does not run

VERIFIED, blocks-alpha rows whose `Reproducer:` line names a live test outside `Makefile`, the sanitizer lists and `live_gate.sh`, and whose text names one of the five files (row text only; 141 blocking VERIFIED rows looked at):

- `write.c`: K017, K135, K171, K190, K208, K211, K225, K231, K234, K236, K262
- `inode_rpc.c`: K156 (also `lookup.c`), K335
- `lookup.c`: K253
- `delegation.c`: K287, K288
- `bufpool.c`: none

## Live reproducers of the guarded rows, once each

`scripts/evidence/second-group-gate/repro.sh`, fcstor005 shared, tcp loopback, `make -j48 all tests/faults/efsd tests/faults/fullwait-client`, `2ef293559e62` and `afccb6613`; none NOTRUN, both trees the same.

| Row | Reproducer | Head | Base |
|---|---|---|---|
| [K287](../k/K287.md) | `scripts/evidence/k285/probe.py` (an observation, asserts only its set-up) | A `pread()` after B's read returns 4096 bytes | same |
| [K288](../k/K288.md) | same run | B `truncate()` and `chmod()`: `ENOSPC` after 0.1 s, no `EIO` | same |
| [K156](../k/K156.md) | `tests/live/member_stop_loop.py`, 20 `SIGTERM` + 20 `SIGKILL` stops. **Rate-type** (the row's `EIO` was 1 in 2,600 runs), one run, no series | 0 application errors, plain and with `y3-not-running-diag-v2.patch` | same |
| [K335](../k/K335.md) | `scripts/evidence/k208/mounted.py together pinned`. **Rate-type** (2 of 64 cells on the old devel), one run | 4 of 4 cells ok | same |

The host stores were not really full: the probe fills one member with a 4 MiB quota, not the rows' amd setup.

## Reproduce

Scripts: `scripts/evidence/second-group-gate/lane.sh`, `scripts/evidence/second-group-gate/live.sh`, `scripts/evidence/second-group-gate/cells.sh`, `scripts/evidence/second-group-gate/k262.sh`, `scripts/evidence/second-group-gate/load.sh`, `scripts/evidence/second-group-gate/mutate2.py`, `scripts/evidence/second-group-gate/mounted2.py`, `scripts/evidence/second-group-gate/revert_open.py`, `scripts/evidence/second-group-gate/repro.sh`. To run: unpack `git archive` of each commit as `~/orcd/scratch/efs/dce4e254f-second/{head,base}-{test,live,perf}` and `head-san` (`k262.sh` and `load.sh` also use `head2`, the same of `2ef293559e62`, and `head2.tar.gz`), take a tracker hold, run the script in a screen. `mutate2.py` and `mounted2.py` are the K410 session's cell (a member that refuses while a flag file exists). `load.sh` needs `tests/k387_cap_cell.py` as of `9b496ef5f` beside it. Logs: `~/orcd/scratch/efs/dce4e254f-second/logs` (kept: a red and torn reads).
