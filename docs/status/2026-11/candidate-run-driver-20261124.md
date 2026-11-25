# Candidate run driver (Task S6, Nov 24)

**Verdict: NOTRUN.** The driver and the machine-readable plan are written and unit-tested with stub commands on the Mac (round 2 after the tech lead's review of `3c959ea91`); no group ran on a host and no candidate is frozen. Phase 2 (a dry run on devel's head on `fstor007` and `node9900`) waits for the tech lead's message.

- **Purpose and gate:** run the [candidate run plan](candidate-run-plan-20261124.md) (every FIXED or VERIFY K row owes one run on the frozen candidate) with one command per host and print a verdict per row. It changes no K row, checklist mark or ledger entry.
- **Source:** branch `claude/s6-candidate-run-430553` on devel `5307d5d24`. Files: `scripts/candidate_run.py`, `scripts/candidate_plan.tsv`, `scripts/candidate_groups.tsv`, `tests/test_candidate_run.py`, this page; the three reproducers `scripts/evidence/k163/live_fence.py`, `scripts/evidence/k111/second_kill.py` and `scripts/evidence/k159/unconsumed_pin.py` now exit non-zero on their own failure verdict.
- **Environment of the checks:** macOS, Python 3 (`python3 tests/test_candidate_run.py`, 9 cases with stub groups). The Mac cannot build EFS: no group ran, and Python 3.9 syntax was not checked on a host.

## The files

| File | What it holds |
| --- | --- |
| `scripts/candidate_plan.tsv` | One line per FIXED or VERIFY row of `docs/status/k/` (132): tier (a live command, b recipe test, c none), run groups, the recipe tests it owes, the qualify gates a Q cell must show for it, transport, members, longest wall time (minutes). |
| `scripts/candidate_groups.tsv` | The 32 run groups: transport, members, estimate, **ceiling `timeout_s`**, `proof` regex, exact command with `{SRC}`, `{FAULTS}`, `{SHA}`, `{DIR}`, `{RDMA_DEV}`, `{RDMA_IP}`. Order is run order. `Q` is six cells, `SI` two transports; `SC` is TCP only (see below). |
| `scripts/candidate_run.py` | The driver. Takes `identity_key` and `candidate_mismatch` from `scripts/qualify.py` and the recipe result of `scripts/make_test_summary.sh`. |
| `tests/test_candidate_run.py` | Plan check: every FIXED or VERIFY row (read with `scripts/check_k_register.py`) has exactly one line; no line names a missing group, recipe test, qualify gate or script; a tier-a row with only `G` and no test is refused; a Q cell needs gates. Driver cases: pass, fail, missing command, NOTRUN by exit 3 and by output, timeout, resume, rerun keeps the first FAIL, stale and failed `G`, wrong commit, merge, LOG, argument refusals. |

A line for a row that is no longer FIXED or VERIFY may stay; a new FIXED or VERIFY row needs a line, or `make test` fails.

## Run a candidate

Build `SRC` and the `EFS_FAULTS=1` tree `FAULTS` from `git archive SHA` (both must report the candidate in `efsd --version`; the driver refuses otherwise). `DIR` is an empty directory outside Git, for example `$HOME/efs-artifacts/s6-20261124/<host>`; the driver refuses a `DIR` inside a Git tree.

```bash
python3 scripts/candidate_run.py --list
```

```bash
python3 scripts/candidate_run.py --dry --src SRC --faults FAULTS --sha SHA --dir DIR --transport tcp
```

```bash
python3 scripts/candidate_run.py --src SRC --faults FAULTS --sha SHA --dir DIR --transport tcp
```

On `fstor007` add `--transport rdma --rdma-dev mlx5_0 --rdma-ip <ipv4 of mlx5_0>` (both are required; the driver also exports `EFS_RDMA_DEV`). Long runs go in `screen` (`SCREENDIR=$HOME/.screen`). Options: `--rows` or `--groups` select; `--rerun` adds an attempt for selected finished groups; `--make-test DIR` answers recipe rows from a result whose `commit` file equals `--sha`, only when `G` did not run here; `--merge DIR` adds another host's run (same commit only).

## What the driver does

- **Groups:** one `bash -c` per group in `SRC`, its own process group, the ceiling `timeout_s` (then SIGTERM, SIGKILL; recorded FAIL TIMEOUT). Every attempt is a line of `DIR/groups.tsv` (attempt number, commit, status, rc, wall time, log `logs/GROUP.N.log`, verdict). Nothing is retried; `--rerun` appends. A finished group is not run again on resume; an interrupted one is.
- **Group verdict:** exit 0 PASS; exit 3 or 77 NOTRUN; any other exit FAIL (127 is "command not found"); exit 0 with a `NOTRUN` word in the output (for the own-run batches also in their per-command logs) is NOTRUN; a group with a `proof` regex (SAN) that never matches its log is NOTRUN ("not shown to be rdma").
- **Rows:** FAIL if any check failed, else NOTRUN if any check was not answered, else PASS; a row with no check is NOTRUN ("no evidence"); tier c (K092) is NOTRUN. A row whose group failed once and passed on a rerun reads `RERUN: passed on attempt N after FAIL on attempt M`. With `--merge`, a FAIL of another source is never overridden by a local PASS.
- **`G` (recipe rows):** `make test-all` runs once through `scripts/make_test_summary.sh`; stale `timings.tsv` and `summary.txt` are deleted before it, and each recipe test is looked up by whole word in this run's `timings.tsv`. A failed, timed-out or result-less `G` makes every recipe row NOTRUN with that reason.
- **`Q` cells:** the row is answered from the verdict of the qualify gates the plan names for it, read from the cell's `run.json` (`qualify.py` exits 3 for a run with a NOTRUN gate; that exit is not used). A gate absent from `run.json` is NOTRUN.
- **`LOG` (K105):** evaluated by the driver at every table: PASS only when at least one group log exists, every file under `DIR` (and merged dirs) was readable and none names `candidate-gone`; a sighting is FAIL ("must be explained").
- **Output:** `DIR/results.tsv`, `DIR/results.md` (headed by the candidate commit), `DIR/groups.tsv`, `DIR/SHA256SUMS` (those three plus `logs/` and `make-test/`, not the sub-drivers' work directories), rewritten after every group and on SIGINT or SIGTERM. Exit 1 when a row is FAIL.

## How a failure reaches each group's exit code

| Group | Command, and where failure becomes the exit code |
| --- | --- |
| G | `scripts/make_test_summary.sh`: 0 PASS or COMPLETE, 1 a test failed, 3 INCOMPLETE; the rows use the per-test lines, not this code |
| DC | `make decoder-check`: make exits non-zero on the first failed target |
| Q3T to Q9R | `scripts/qualify.py run`: 0 PASS, 1 FAIL, 3 NOTRUN; rows use the gates in `run.json` |
| OT, OR | `scripts/evidence/x6/own_runs.sh`: 1 if any `.cmds` file failed; `run_cmds.sh`: 1 if any repetition's command exited non-zero (each command's own exit) |
| SC | ten runs of `tests/test_k38_shared_chunk_pressure.py --clients 2`, `exit 1` on the first non-zero (the test asserts on EIO and torn reads; not re-read here) |
| SAN | `tests/sanitizer_check.sh asan`, then `tsan`: 1 on a failed run, 3 NOTRUN without the runtime; `proof` needs an `rdma` word in the log |
| E3 | `tests/test_e3_catchup.py 3` and `5`: the test exits non-zero on a mismatch; NOTRUN prints a NOTRUN line |
| SIT, SIR | `run_cmds.sh` over `tcp-h15.cmds`: each command's exit |
| SK | `scripts/soak.py`: non-zero when a check or an assert fails, 77 is a skip |
| Ha, Hb, Hc, Hd, He, Hg, Hh | `scripts/evidence/v1/common.py` `main`: 0 only when every `VERDICT` row passed, 1 otherwise, 3 NOTRUN without FUSE |
| K111 | `scripts/evidence/k111/second_kill.py --rounds 60`, 3 and 5 members: now 1 unless all rounds ran, no fsync stayed at EIO and no readback differed (K111 Owed) |
| K125 | `tests/live/append_failover.py`: its own `rc` (1 on a failed check) |
| K106 | `tests/test_k106_halt_fsync_live.py`: any operation error fails; NOTRUN prints a NOTRUN line and exits 0 |
| LF | six parallel copies of `scripts/evidence/k163/live_fence.py {SRC} 6` (36 fences), exit 1 if any copy failed; each copy now exits 1 when any round's `raft-session fence` exits non-zero (K163 Invariant: the fence completes) |
| RH | the four K164 and K166 scripts joined with `&&`: 0 no defect, 1 defect, 2 setup failure (FAIL here: no evidence is not a pass, and the plan reads it as not a pass); the scripts print `NOTRUN` without the fault client, which the driver maps |
| PN | `scripts/evidence/k159/unconsumed_pin.py`: now exits 1 when the other mount's rename, truncate or unlink of a pinned name is blocked or refused; the lease counts are reported, not asserted |
| ML | `K161_SUITE=1 scripts/evidence/k161/mkdir_create_loop.py`: 1 on any failure (K161 Invariant) |
| LOG | evaluated by the driver as above |

## Ceilings

`timeout_s` is the script's own deadline where it has one (SI 28,800 s; SK 4 h plus margin), else the plan page's estimate in seconds, with a 600 s floor for single-script reproducers whose page time is a few seconds. Hh, K111 (60 rounds twice) and ML are unmeasured guesses of mine (3600, 7200, 1800 s), not existing budgets: say if one should differ. A group over its ceiling is a FAIL, never a longer wait.

## Findings for the plan page (not corrected here)

- **No RDMA soak.** `scripts/soak.py` strips every `EFS_*` variable and sets `EFS_TRANSPORT=tcp` (`run`, lines 619 to 621). The plan page's `SK` row (line 41, "5 to 7 members, RDMA", `EFS_TRANSPORT=rdma`) credits an RDMA soak to **K015, K029 and K043** ("4 h RDMA soak with the kill schedule"); the group `SK` is labelled tcp and the exported variable does nothing.
- **No RDMA mode in `SC`.** `tests/test_k38_shared_chunk_pressure.py` never selects a transport and no RDMA address is passed to its members, so the "tcp, then rdma" cell of K038, K040 and K153 (page line 36) cannot be shown by it; the group `SCR` was removed. K040 reads "TCP and RDMA" on the plan page and is now TCP only.
- **Reproducer exit codes before this round:** `live_fence.py`, `second_kill.py` and `unconsumed_pin.py` returned 0 whatever they saw; `live_fence.py` also ran one copy of six rounds, not six copies in parallel.
- **`qualify.py` exit 3** for a run with a NOTRUN gate (page line 44 had the risk the wrong way round).

## Where a K row's Reproducer and the plan differ (listed, not chosen)

| Row | K row says | The plan and driver run |
| --- | --- | --- |
| K106 | `tests/test_k106_inflight_live.py` and the halt-fsync gate | `test_k106_inflight_live` is now a recipe test of the row (in `G`) and the hand test `tests/test_k106_halt_fsync_live.py` runs as group `K106` (4 of 30 still fail on the fixed tree, so it will FAIL until decided) |
| K159 | `tests/test_k131_rename_open.py`, `tests/test_k159_lookup_pin.py`, `tests/test_k159_lookup_retry.py` | the last two are now listed as recipe tests of the row; `PN` is extra and checks only that other mounts are not blocked |
| K038 | `ior hard` rerun on a wave 91 build, user acceptance; the plan says `--cases 8:2` | `Hh` runs the script's default cases (`4:1,36:9`) and `SC` is TCP only; `--cases 8:2` is not run |
| K157 | E2 stop and start gate at 6 and 9 members and on RDMA; `qualify.py` 6 members `--gates d4-progress,posix-durability` | the whole `Q6T` cell runs and only its `d4-progress` and `posix-durability` gates answer the row; 9 members and RDMA are not requested for K157 |
| K163 | `live_fence.py`: 72 of 72 on the fix | six parallel copies of six rounds (36 fences, plan "36 of 36") |
| K111 | 60 rounds at 3 and 5 members | `--rounds 60` at both (was 20) |
| K016 | RDMA cells read through the checked GET | `Q3T` answers with `fragment-integrity`; the RDMA cells answer with `e1-manifest` (my choice, no gate is named for it) |
| K015, K029, K043 | RDMA soak | tcp soak, see above |

## Not verified

No group ran. The commands' flags were read in the scripts' argument parsers, not run (`--work`, `--rel`, `--root`, `--port`). The `proof` of `SAN` assumes the sanitizer log says "rdma"; the first host run will show. The `Q` row-to-gate mapping (`gates` column) is taken from the plan page's row text. Remaining gate: phase 2.
