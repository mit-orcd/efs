# Gate 1.0.1 part 1: slow-test timing on node9901, devel and 1.0, Dec 24

Purpose: explain the part 1 timing of three slow tests against the gate budgets, and record the other test-slow files
as read, not run. Linked item: [the 1.0.1 freeze page](alpha-1.0.1-freeze-20261223.md).

## Measured so far (node9901, one run at a time)

Gate budget maxima from `tests/budgets.tsv` on this host: `test_e3_catchup.py 5` 129.1 s, `test_w159_apply_wait.py`
56.8 s, `test_pump_logging.py` 89.3 s.

| test | devel `6d6aa00c1f` (wall s) | 1.0 (wall s) | budget (s) | note |
|---|---|---|---|---|
| `test_e3_catchup.py` | 5 members, 6 rounds: 226, 222 (own time 218, 215) | 3 members (default), 4 rounds: 148, 156 (own time 143, 152); 5 members, 6 rounds, five reruns below | 129.1 | 1.0 with 3 members is not the same size; see below |
| `test_w159_apply_wait.py`, round 1 | 61 | 60 | 56.8 | |
| `test_w159_apply_wait.py`, round 2 | 105 | 95 | 56.8 | |
| `test_pump_logging.py`, round 1 | 87 | 129 | 89.3 | |
| `test_pump_logging.py`, round 2 | 89 | 126 | 89.3 | |

The 1.0 runs used the 1.0 tree built for these timings; its build id was not re-checked for this page.

## Reruns, node9901 held alone, Dec 24 (03:13 to 03:38)

Runner: a one-off script on node9901 (not committed), run in order: five `test_e3_catchup.py 5` on the 1.0 tree
`ecacc717ac-k538v10-549660` (labelled 1.0 (d6c2a095ec, sent as ecacc717ac)), then `test_w159_apply_wait.py` twice on 1.0,
then twice on devel `6d6aa00c1f`. Each run's wall time is from the runner log; the own time and max catch-up are the test's PASS line.

| run | wall (s) | own time (s) | other figures |
|---|---|---|---|
| `test_e3_catchup.py 5`, 1.0, run 1 | 226 | 220 | 6 rounds, 19138 acknowledged files, max catch-up 1.16 s, PASS |
| `test_e3_catchup.py 5`, 1.0, run 2 | 239 | 232 | 6 rounds, 20481 acknowledged files, max catch-up 1.74 s, PASS |
| `test_e3_catchup.py 5`, 1.0, run 3 | 247 | 239 | 6 rounds, 20533 acknowledged files, max catch-up 1.38 s, PASS |
| `test_e3_catchup.py 5`, 1.0, run 4 | 248 | 241 | 6 rounds, 22053 acknowledged files, max catch-up 2.11 s, PASS |
| `test_e3_catchup.py 5`, 1.0, run 5 | 235 | 228 | 6 rounds, 19619 acknowledged files, max catch-up 1.69 s, PASS |
| `test_w159_apply_wait.py`, 1.0, run 1 | 61 | | apply wait PASS |
| `test_w159_apply_wait.py`, 1.0, run 2 | 104 | | apply wait PASS |
| `test_w159_apply_wait.py`, devel, run 1 | 62 | | apply wait PASS |
| `test_w159_apply_wait.py`, devel, run 2 | 100 | | apply wait PASS |

All five e3 runs on 1.0 were over the 129.1 s budget, with wall times from 226 s to 248 s. Every w159 run on both builds was over the 56.8 s budget:
61 and 62 s on the first round, 104 and 100 s on the second. The reruns do not separate 1.0 from devel: devel's 5-member
e3 runs are the earlier ones on this page (226 and 222 s, the same night, not in turns with 1.0's), and the w159 pairs are one run each per round.

## Member counts: the e3 comparison is not like for like

The first runner passed `5` as an argument to the devel runs only. The 1.0 runs had no argument and used the default of
three members. So the two e3 totals are not a speed comparison. The 1.0 run with five members is in the reruns section above.

## Harness differences: the arguments are equal, the shared harness is not

Both builds run w159 and pump with no arguments. The test files are identical in the two trees. The shared harness is
not: `tests/k33_daemons.py` differs by 44 lines (the one-time cluster init step, unmount and mount-root handling), and
`scripts/evidence/pump-logging/` differs by two lines. Neither difference has been measured for its time cost.

The pump's 40 s gap between the builds is not placed in a phase. The test prints one PASS line and no timestamps, so the
gap sits in setup or teardown, not in the measured runs. A timed copy of the test would show which.

The reruns owed above are done (table in the reruns section).

## Test-slow files read, not run

Fourteen test-slow files were read (no run) for joins while a listed member is down, status words from K387, K484,
K475 and K498, and expectations at the connection limit. The reading found no such status word and no
connection-limit expectation in them. The one join-while-down case, `test_k33_growth.py`, is the K33 fix on devel.

The fourteen files: `test_k35_fsync_degraded.py`, `test_k121_late_entry.py`, `test_mount_silent_member.py`,
`test_k38_shared_chunk_pressure.py`, `test_b6_unavailable.py`, `test_d4_progress.py`, `test_d4_plateau.py`,
`test_k136_replica_digest.py`, `test_pump_logging.py`, `posix/posix_expiry.py`, `test_w159_apply_wait.py`,
`test_e3_catchup.py`, `test_k22_snapshot_import.py`, and `test_k33_growth.py`.

Per-file join and stop details were not written down in the reading, so this page does not restate them.
