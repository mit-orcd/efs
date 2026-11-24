# Candidate run driver (Task S6, Nov 24)

**Verdict: NOTRUN.** The driver and the machine-readable plan are written and unit-tested with stub commands on the Mac; no group ran on a host and no candidate is frozen. Phase 2 (a dry run on devel's head on `fstor007` and `node9900`) is not done.

- **Purpose and gate:** run the [candidate run plan](candidate-run-plan-20261124.md) (every FIXED or VERIFY K row owes one run on the frozen candidate) with one command per host and print a verdict per row. It changes no K row, checklist mark or ledger entry.
- **Source:** branch `claude/s6-candidate-run-430553`, cut from devel `86a61fa18`; new files `scripts/candidate_run.py`, `scripts/candidate_plan.tsv`, `scripts/candidate_groups.tsv`, `tests/test_candidate_run.py`, this page; one line in `Makefile` (the `test` recipe) and one row in `tests/budgets.tsv`.
- **Environment of the checks:** macOS, Python 3, `python3 tests/test_candidate_run.py` (4 cases, stub groups) and `python3 tests/test_make_test_recipe.py` (budgets PASS). The Mac cannot build EFS, so `make docs-check` runs here but no group does.

## The files

| File | What it holds |
| --- | --- |
| `scripts/candidate_plan.tsv` | One line per FIXED or VERIFY row of `docs/status/k/`: row, tier (a live command, b recipe test, c none), run groups, the recipe tests it owes, transport, members, longest wall time (minutes). Copied from the plan page's "Rows by run" table (132 rows). |
| `scripts/candidate_groups.tsv` | The 33 run groups of the plan's "The runs" table (`G`, `Q3T` to `Q9R`, `OT`, `OR`, `SCT`, `SCR`, `SIT`, `SIR`, `Ha` to `Hh`, `K111`, `K125`, `K106`, `LF`, `RH`, `PN`, `ML`, `LOG`, ...): transport, members, minutes, exact command with `{SRC}`, `{FAULTS}`, `{SHA}`, `{DIR}`, `{RDMA_DEV}`, `{RDMA_IP}`. Order is run order. The plan's `Q` is the six cells, `SC` two transports, `SI` two transports. |
| `scripts/candidate_run.py` | The driver. Reuses `scripts/qualify.py` `write_sums` for `SHA256SUMS` and the `timings.tsv` and `summary.txt` of `scripts/make_test_summary.sh`. |
| `tests/test_candidate_run.py` | Fails when a FIXED or VERIFY row (read with `scripts/check_k_register.py`) has no plan line or two, when a line names a missing group or recipe test, or when a group command names a script that is not in the tree; plus the driver cases (pass, fail, missing command rc 127, resume, recipe tests). |

When a row's state changes the plan line stays (a line for a VERIFIED row is allowed); a new FIXED or VERIFY row needs a line, or `make test` fails.

## Run a candidate

Build `SRC` and the `EFS_FAULTS=1` tree `FAULTS` from `git archive SHA` as in the plan's reproduction section; `DIR` is an empty directory outside Git (for example `$HOME/efs-artifacts/s6-20261124/<host>`).

```bash
python3 scripts/candidate_run.py --list
```

```bash
python3 scripts/candidate_run.py --dry --src SRC --faults FAULTS --sha SHA --dir DIR --transport tcp
```

```bash
python3 scripts/candidate_run.py --src SRC --faults FAULTS --sha SHA --dir DIR --transport tcp
```

On `fstor007` add `--transport rdma --rdma-dev mlx5_0 --rdma-ip <ipv4 of mlx5_0>`. A group of the other transport is NOTRUN ("needs a rdma host"). Long runs go in `screen` (`SCREENDIR=$HOME/.screen`); the driver rewrites `DIR/groups.tsv` after every group, so a killed run resumes with the same command and skips finished groups. Options: `--rows K001,K002` or `--groups OT,Ha` select; `--rerun` runs finished selected groups again; `--make-test DIR` answers the recipe rows from an existing `timings.tsv` and `summary.txt`; `--merge DIR` adds another host's `groups.tsv`, so the two hosts' runs give one table.

## What the driver does and does not do

- A group runs once in `SRC` (`bash -c`, `EFS_TRANSPORT` set); rc, wall time and `DIR/logs/GROUP.log` go to `DIR/groups.tsv`. It never retries and adds no timeout, sleep or longer limit.
- Group `G` (`make test-all` through `scripts/make_test_summary.sh`) runs once; each recipe row is answered from its `timings.tsv` line (a test name must match as a whole word; a name absent from the result, or listed NOTRUN, is NOTRUN).
- Row verdict: FAIL if any of its groups or tests failed (the reason names the first), else NOTRUN if any was not run (reason says which), else PASS. Tier c (K092) is NOTRUN, "no command asserts this row".
- Output: `DIR/results.tsv`, `DIR/results.md` (row, verdict, reason, wall) and `DIR/SHA256SUMS`. Exit 1 when a row is FAIL.
- A group's PASS means its command exited 0, which is the plan's pass rule only where the command exits non-zero on a failed check. The `Q` cells, for example, must also be read for the `topology` NOTRUN of the plan; the table does not read inside `results.tsv` files of the sub-drivers.

## Plan rows whose command is not fully settled

- K092: no command (plan gap); NOTRUN by design.
- K106 (`tests/test_k106_halt_fsync_live.py`, by hand, fails 4 of 30 on the fixed tree), K111 (`scripts/evidence/k111/second_kill.py`; flags `--rel --root --port --members` chosen here, 3 and 5 members, ports 19600 and 19650, default 20 rounds) and K125 (`tests/live/append_failover.py` with the plan's flags; `--rel` is `SRC`, `--root` and `--port 19500` chosen here) are in no `.cmds` file.
- K018, K038 (`Hh`): `scripts/evidence/k18/ior_hard.py` runs with its default cases (`4:1,36:9`) and needs ior and MPI from the shared ORCD home; the plan's K038 case `--cases 8:2` is not run.
- K159 `PN` counts and timings only; K161 `ML` runs only with `K161_SUITE=1`; `LOG` greps `DIR` only, so it covers the groups of this directory.
- K022, K108, K109, K113 (`SIT`, `SIR`): up to 8 h each, never measured; RDMA reuses `tcp-h15.cmds` (no `rdma-h15.cmds` exists; `run_cmds.sh` sets the transport).

## Not verified

No group ran; the plan's wall times are the page's estimates. The group commands were checked for existing scripts only; flags of the `scripts/evidence/` reproducers (`--work`) were read in their argument parsers, not run. Python 3.9 syntax was not checked on a host. Remaining gate: phase 2, the dry run on devel.
