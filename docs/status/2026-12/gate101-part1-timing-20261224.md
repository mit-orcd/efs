# Gate 1.0.1 part 1: slow-test timing on node9901, devel and 1.0, Dec 24

Purpose: explain the part 1 timing of three slow tests against the gate budgets, and record the other test-slow files
as read, not run. Linked item: [the 1.0.1 freeze page](alpha-1.0.1-freeze-20261223.md).

## Measured so far (node9901, one run at a time)

Gate budget maxima from `tests/budgets.tsv` on this host: `test_e3_catchup.py 5` 129.1 s, `test_w159_apply_wait.py`
56.8 s, `test_pump_logging.py` 89.3 s.

| test | devel `6d6aa00c1f` (wall s) | 1.0 (wall s) | budget (s) | note |
|---|---|---|---|---|
| `test_e3_catchup.py` | 5 members, 6 rounds: 226, 222 (own time 218, 215) | 3 members (default), 4 rounds: 148, 156 (own time 143, 152) | 129.1 | not the same size; see below |
| `test_w159_apply_wait.py`, round 1 | 61 | 60 | 56.8 | |
| `test_w159_apply_wait.py`, round 2 | 105 | 95 | 56.8 | |
| `test_pump_logging.py`, round 1 | 87 | 129 | 89.3 | |
| `test_pump_logging.py`, round 2 | 89 | 126 | 89.3 | |

The 1.0 runs used the 1.0 tree built for these timings; its build id was not re-checked for this page.

## Member counts: the e3 comparison is not like for like

The first runner passed `5` as an argument to the devel runs only. The 1.0 runs had no argument and used the default of
three members. So the two e3 totals are not a speed comparison. The 1.0 run with five members is still owed.

## Harness differences: the arguments are equal, the shared harness is not

Both builds run w159 and pump with no arguments. The test files are identical in the two trees. The shared harness is
not: `tests/k33_daemons.py` differs by 44 lines (the one-time cluster init step, unmount and mount-root handling), and
`scripts/evidence/pump-logging/` differs by two lines. Neither difference has been measured for its time cost.

The pump's 40 s gap between the builds is not placed in a phase. The test prints one PASS line and no timestamps, so the
gap sits in setup or teardown, not in the measured runs. A timed copy of the test would show which.

Still owed when node9901 is free: `test_e3_catchup.py 5` on 1.0, and `test_w159_apply_wait.py` twice more on each build.

## Test-slow files read, not run

Fourteen test-slow files were read (no run) for joins while a listed member is down, status words from K387, K484,
K475 and K498, and expectations at the connection limit. The reading found no such status word and no
connection-limit expectation in them. The one join-while-down case, `test_k33_growth.py`, is the K33 fix on devel.

The fourteen files: `test_k35_fsync_degraded.py`, `test_k121_late_entry.py`, `test_mount_silent_member.py`,
`test_k38_shared_chunk_pressure.py`, `test_b6_unavailable.py`, `test_d4_progress.py`, `test_d4_plateau.py`,
`test_k136_replica_digest.py`, `test_pump_logging.py`, `posix/posix_expiry.py`, `test_w159_apply_wait.py`,
`test_e3_catchup.py`, `test_k22_snapshot_import.py`, and `test_k33_growth.py`.

Per-file join and stop details were not written down in the reading, so this page does not restate them.
