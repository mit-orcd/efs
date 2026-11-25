# Candidate run driver (Task S6, Nov 24)

**Verdict: NOTRUN.** The driver and the machine-readable plan are written and unit-tested with stub commands on the Mac (round 3: one directory is one attempt, `--combine`); no group ran on a host and no candidate is frozen. Phase 2 (a dry run on devel's head on `fstor007` and `node9900`) waits for the tech lead's message.

- **Purpose and gate:** run the [candidate run plan](candidate-run-plan-20261124.md) (every FIXED or VERIFY K row owes one run on the frozen candidate) with one command per host and print a verdict per row. It changes no K row, checklist mark or ledger entry.
- **Source:** branch `claude/s6-candidate-run-430553` on devel `5307d5d24`. Files: `scripts/candidate_run.py`, `scripts/candidate_plan.tsv`, `scripts/candidate_groups.tsv`, `tests/test_candidate_run.py`, this page; the three reproducers `scripts/evidence/k163/live_fence.py`, `scripts/evidence/k111/second_kill.py` and `scripts/evidence/k159/unconsumed_pin.py` now exit non-zero on their own failure verdict.
- **Environment of the checks:** macOS, Python 3 (`python3 tests/test_candidate_run.py`, 9 test cases with stub groups). The Mac cannot build EFS: no group ran, and Python 3.9 syntax was not checked on a host.

## The files

| File | What it holds |
| --- | --- |
| `scripts/candidate_plan.tsv` | One line per FIXED or VERIFY row of `docs/status/k/` (134; K165 and K169 added Nov 24 after the wave 124 gate, K170 is OPEN and not in the plan): tier (a live command, b recipe test, c none), run groups, the recipe tests it owes, the qualify gates a Q cell must show for it, transport, members, longest wall time (minutes). |
| `scripts/candidate_groups.tsv` | The 30 run groups: transport, members, estimate, **ceiling `timeout_s`** and its source, `proof`, exact command with `{SRC}`, `{FAULTS}`, `{SHA}`, `{DIR}`, `{RDMA_DEV}`, `{RDMA_IP}`. Order is run order. `Q` is six cells, `SI` two transports; `SC` is TCP only (see below). |
| `scripts/candidate_run.py` | The driver. Takes `identity_key` and `candidate_mismatch` from `scripts/qualify.py` and the recipe result of `scripts/make_test_summary.sh`. |
| `tests/test_candidate_run.py` | Plan check: every FIXED or VERIFY row (read with `scripts/check_k_register.py`) has exactly one line; no line names a missing group, recipe test, qualify gate or script; a tier-a row with only `G` and no test is refused; a Q cell needs gates. Driver cases (verdicts asserted per row): pass, fail, missing command, NOTRUN by exit 3 and by verdict line, a FAIL line with exit 0, timeout (children killed), interrupt, Q gates and an absent gate, stale and failed `G`, a failure with no timing line, OVERBUDGET, wrong commit, a non-empty directory, `--combine` (missing directory, foreign commit, FAIL on one host and PASS on the other). |

A line for a row that is no longer FIXED or VERIFY may stay; a new FIXED or VERIFY row needs a line, or `make test` fails.

## Run a candidate

Build `SRC` and the `EFS_FAULTS=1` tree `FAULTS` from `git archive SHA` (both must report the candidate in `efsd --version`; the driver refuses otherwise). `DIR` is an **empty or absent** directory outside Git, for example `$HOME/efs-artifacts/s6-20261124/<host>-1`. One `DIR` is one attempt on one host: there is no resume, rerun or merge. A second attempt gets a new `DIR`.

```bash
python3 scripts/candidate_run.py --list
```

```bash
python3 scripts/candidate_run.py --dry --src SRC --faults FAULTS --sha SHA --dir DIR --transport tcp
```

```bash
python3 scripts/candidate_run.py --src SRC --faults FAULTS --sha SHA --dir DIR --transport tcp
```

On `fstor007` add `--transport rdma --rdma-dev mlx5_0 --rdma-ip <ipv4 of mlx5_0>` (both required; the driver also exports `EFS_RDMA_DEV`). Long runs go in `screen` (`SCREENDIR=$HOME/.screen`). `--rows` or `--groups` select. `--make-test DIR` answers recipe rows from a result when `G` is not run here; its `commit` file is the operator's word (when `G` runs here, the driver writes it).

```bash
python3 scripts/candidate_run.py --combine DIR1 DIR2 [--ignore DIR:GROUP] [--incomplete-ok]
```

**The combine rule (per check):** FAIL if any attempt has it FAIL; else NOTRUN if any attempt has it NOTRUN; else PASS. Every attempt writes every check of its rows to `results.tsv`; a check it did not run (a group of the other transport, a group not selected, a group not reached, G without a result) is written `key:SKIP`. SKIP counts for nothing: next to a PASS it is ignored, and a check that only has SKIP (or nothing left after `--ignore`) is NOTRUN, so a row never passes on fewer checks than the plan names. In the attempt itself a SKIP counts as NOTRUN for the row. A row is the worst of its checks (no check at all: NOTRUN). Every attempt (host, directory, verdict) is listed.

**Round-5 rules.**
- `--transport rdma` skips every tcp group (SKIP) and `--groups X` runs every group of every row naming X (so the other groups of those rows run too). A row not requested is not written at all; `--combine` prints a plan row no attempt lists as NOTRUN "in no attempt". `--ignore` on a group that passed is refused.
- A hung or interrupted group is killed with SIGINT and SIGTERM blocked from the moment the timeout or first interrupt fires until the record is on disk; a stop request that arrives meanwhile stays pending and stops the driver right after the record is written (the run is then `interrupted`). The log is read afterwards in every case. A group that never got its record (the driver died) is read at `--combine --incomplete-ok` time for `VERDICT ... FAIL` lines, failed repetitions and qualify's `[ts] gate NAME FAIL` lines; such a FAIL cannot be ignored.
- A Q cell whose `run.json` is missing (qualify writes it only at the end) takes a gate's FAIL from the `[ts] gate NAME FAIL` line in its log. An RDMA gate that failed stays FAIL without the device proof.
- G answers a test as PASS only when G finished; after a timeout or interrupt a partial result can still FAIL a test, never PASS it, and the note lists the `tmp/fail-*.log` files left in the tree.
- `complete` is part of `SHA256SUMS` and checked by `--combine`. A process of another user (EPERM) is treated as gone and never signalled.


- **Refusals (nothing is printed as a result):** a directory that is missing, named twice, without `results.tsv` and `groups.tsv` matching its `SHA256SUMS`, without the `complete` marker (the driver writes it last; `interrupted` is also refused), or that carries another commit or another hash of the plan and groups files.
- **`--incomplete-ok`** accepts an interrupted or crashed attempt and folds in, per row, what its `groups.tsv` recorded: a FAIL, or a group that was `started` with no record (NOTRUN, "started, no record").
- **`--ignore DIR:GROUP`** (repeatable): after reading its log, the operator leaves one inconclusive (NOTRUN) group of one attempt out; the table says "ignored by operator: DIR:GROUP, was NOTRUN (note)". A FAIL cannot be ignored (the table says so); a typo is an error.
- Before a group runs, `groups.tsv` gets a `started` line (and `results.tsv` is rewritten); the result replaces it.

## What the driver does

- **Groups:** one `bash -c` per group in `SRC` with the ceiling `timeout_s`. On a timeout or SIGINT or SIGTERM it kills the group's whole process tree by parent links (SIGTERM, then SIGKILL; tests and `qualify.py` start their own sessions, which a process-group kill misses) and records FAIL TIMEOUT or NOTRUN interrupted; the groups not reached are NOTRUN. `DIR/groups.tsv` has one line per group, logs are `DIR/logs/GROUP.log`.
- **Group verdict:** a line `VERDICT <name> FAIL` is FAIL whatever the exit code; otherwise exit 0 PASS, exit 3 or 77 NOTRUN, any other exit FAIL (127 is "command not found"). A NOTRUN verdict line (`VERDICT <name> NOTRUN`, a line starting `NOTRUN`, or `<label>: NOTRUN`) with exit 0 is NOTRUN; the word in prose is not. A group with a `proof` that its output does not show (OR, SIR) is NOTRUN.
- **Rows:** worst of their checks; a row with no check is NOTRUN ("no evidence"); tier c is NOTRUN.
- **`G`:** `make test-all` runs once through `scripts/make_test_summary.sh`; stale `timings.tsv` and `summary.txt` are deleted first. Each recipe test is looked up by whole word: failed in `timings.tsv` or listed as a failure in `summary.txt` is FAIL (also when it has no timing line), listed NOTRUN is NOTRUN, absent is NOTRUN, an OVERBUDGET test passes with "(OVERBUDGET)" in the reason. A failed or result-less `G` makes the recipe rows NOTRUN with that reason.
- **`Q` cells:** each row is answered from the gates the plan names for it in the cell's `run.json`; `qualify.py` exit 3 does not decide. A gate absent from `run.json` is NOTRUN.
- **Output:** `DIR/results.tsv` (with commit, host and the checks), `DIR/results.md`, `DIR/groups.tsv`, `DIR/SHA256SUMS` (those, `logs/` and `make-test/`, not the sub-drivers' stores), rewritten after every group and on interrupt. Exit 1 when a row is FAIL.

## How a failure reaches each group's exit code

| Group | Command, and where failure becomes the exit code |
| --- | --- |
| G | `scripts/make_test_summary.sh`: 0 PASS or COMPLETE, 1 a test failed, 3 INCOMPLETE; the rows use the per-test lines |
| DC | `make decoder-check`: make exits non-zero on the first failed target |
| Q3T to Q9R | `scripts/qualify.py run`: 0 PASS, 1 FAIL, 3 NOTRUN; rows use the gates in `run.json`. The RDMA cells need a gate `result.json` that records `--rdma-dev` as present (`host_env`); this shows the device was named and exists, not that traffic used it |
| OT, OR | `scripts/evidence/x6/own_runs.sh`: 1 if any `.cmds` file failed; `run_cmds.sh`: 1 if any repetition's command exited non-zero. The per-command logs are also read for the verdict lines |
| SC | ten runs of `tests/test_k38_shared_chunk_pressure.py --clients 2`, `exit 1` on the first non-zero (the test asserts on EIO and torn reads; not re-read here) |
| SAN | `tests/sanitizer_check.sh asan`, then `tsan`: 1 on a failed run, 3 NOTRUN without the runtime. **Labelled tcp**: the script never reads `EFS_RDMA_DEV` and its log names `rdma_handler_alignment`, so it cannot show an RDMA run |
| E3 | `tests/test_e3_catchup.py 3` and `5`: non-zero on a mismatch |
| SIT, SIR | `run_cmds.sh` over `tcp-h15.cmds`: each command's exit |
| SK | `scripts/soak.py`: non-zero when a check fails, 77 is a skip; tcp |
| Ha, Hb, Hc, Hd, He, Hg, Hh | `scripts/evidence/v1/common.py` `main`: 0 only when every `VERDICT` row passed, 1 otherwise, 3 NOTRUN without FUSE |
| K111 | `scripts/evidence/k111/second_kill.py --rounds 60`, 3 and 5 members: 1 unless every round ran, every write succeeded, no fsync stayed at EIO and **every readback matched** (a readback that fails with an errno is not a match) |
| K125 | `tests/live/append_failover.py`: its own `rc` |
| K106 | `tests/test_k106_halt_fsync_live.py`: any operation error fails; NOTRUN prints a NOTRUN line, exit 0 |
| LF | six parallel copies of `scripts/evidence/k163/live_fence.py {SRC} 6` (36 fences), exit 1 if any failed; each copy exits 1 when any `raft-session fence` exits non-zero |
| RH | the four K164 and K166 scripts joined with `&&`: 0 no defect, 1 defect, 2 setup failure (FAIL here), `NOTRUN` without the fault client |
| PN | `scripts/evidence/k159/unconsumed_pin.py`: exits 1 when the other mount's rename, truncate or unlink of a pinned name is blocked or refused. **This is a different property from K159's invariant** (a rename over a name is atomic for a concurrent open), which `tests/test_k131_rename_open.py` in `G` covers; lease counts are reported, not asserted |
| RN | K165's three fault-build reproducers (`held_pin_truncate.py` in hold mode and `MODE=fail`, `split_drop.py`): exit 1 on a violation, 2 on a setup failure (both read as FAIL here) |
| ML | `K161_SUITE=1 scripts/evidence/k161/mkdir_create_loop.py`: 1 on any failure |

## Ceilings

Each group's `timeout_s` has its source in the `ceiling_src` column of `scripts/candidate_groups.tsv`: an existing budget (`SC` 200 s = 10 x the 20 s of `tests/budgets.tsv:95`; `E3` 475 s = 200 + 275 s, lines 110 and 112), else the plan page's estimate in seconds. The plan's 8 h for SI is its own number: neither `run_cmds.sh` nor the `.cmds` file carries a deadline. A 600 s floor for single-script reproducers whose page time is seconds, and the guesses for `Hh` (3600), `K111` (7200) and `ML` (1800), are mine and marked so. A group over its ceiling is a FAIL, never a longer wait.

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
| K015, K029, K043 | RDMA soak | tcp soak, see above |
| K105 | a `candidate-gone` line observed in a run (or the next sighting explained), to show the new branch ran | **NOTRUN, tier c.** Absence of the line proves nothing and the member logs are mostly not under `DIR`; no group keeps them. Needs a group that keeps member logs and greps them |
| K049 | asan then tsan on an RDMA host | `SAN` is tcp (see its row above); K049's RDMA part is not shown by any group |
| K016 (RDMA cells) | RDMA cells read through the checked GET | `Q3R`, `Q6R`, `Q9R` answer with `e1-manifest` (**my choice**, no gate is named) |
| OR, SIR | RDMA | NOTRUN unless the output shows `transport rdma`; efsd prints no transport line, so expect NOTRUN until the product or a harness prints one |

## Phase 2 commands (prepared, not run)

On each host: `SHA` is the devel head of the wave before the run, `SRC=/tmp/efs-s6-src` and `FAULTS=/tmp/efs-s6-faults` come from `COPYFILE_DISABLE=1 git archive SHA | gzip | orcd HOST "tar -xz -C DIR"`; build `SRC` with `make -j16 all efsd` and `FAULTS` with `EFS_FAULTS=1 make -j16 all efsd tests/faults/efsd tests/faults/symlink-replay-client`; check both with `efsd --version`. Artifacts: `$HOME/efs-artifacts/s6-20261124/{tcp,rdma}` (the driver wants them absent or empty) and the console copy `.../{tcp,rdma}.out` beside them. Screens: `s6-tcp` on node9900, `s6-rdma` on fstor007, `SCREENDIR=$HOME/.screen`.

```bash
# node9900
SCREENDIR=$HOME/.screen screen -dmS s6-tcp bash -c 'cd /tmp/efs-s6-src && python3 scripts/candidate_run.py --transport tcp --src /tmp/efs-s6-src --faults /tmp/efs-s6-faults --sha SHA --dir $HOME/efs-artifacts/s6-20261124/tcp > $HOME/efs-artifacts/s6-20261124/tcp.out 2>&1'
# fstor007: IP = the IPv4 of the netdev behind mlx5_0 (ls /sys/class/infiniband/mlx5_0/device/net, then ip -br a)
SCREENDIR=$HOME/.screen screen -dmS s6-rdma bash -c 'cd /tmp/efs-s6-src && python3 scripts/candidate_run.py --transport rdma --rdma-dev mlx5_0 --rdma-ip IP --src /tmp/efs-s6-src --faults /tmp/efs-s6-faults --sha SHA --dir $HOME/efs-artifacts/s6-20261124/rdma > $HOME/efs-artifacts/s6-20261124/rdma.out 2>&1'
# afterwards, on the Mac with both directories copied back (SHA256SUMS first)
python3 scripts/candidate_run.py --combine tcp rdma --plan scripts/candidate_plan.tsv
```

Group order and expected wall time (the order of `candidate_groups.tsv`, shortest first, so a group that breaks early is seen early):

**TCP order** (file order = run order, shortest first; cumulative start in minutes):

| # | group | members | wall min | ceiling s | starts at min |
| --- | --- | ---: | ---: | ---: | ---: |
| 1 | Hh | 3 | 0 | 3600 | 0 |
| 2 | Ha | 3 | 1 | 600 | 0 |
| 3 | Hb | 3 | 1 | 600 | 1 |
| 4 | Hc | 3 | 1 | 600 | 2 |
| 5 | He | 3 | 1 | 600 | 3 |
| 6 | K106 | 3 | 1 | 600 | 4 |
| 7 | Hd | 3 | 2 | 600 | 5 |
| 8 | K125 | 3 | 3 | 600 | 7 |
| 9 | PN | 3 | 3 | 600 | 10 |
| 10 | RH | 3 | 5 | 600 | 13 |
| 11 | SC | 3 | 10 | 200 | 18 |
| 12 | E3 | 5 | 10 | 475 | 28 |
| 13 | RN | 3 | 10 | 600 | 38 |
| 14 | SAN | 0 | 18 | 1080 | 48 |
| 15 | LF | 4 | 20 | 1200 | 66 |
| 16 | G | 3 | 30 | 1800 | 86 |
| 17 | K111 | 5 | 30 | 7200 | 116 |
| 18 | ML | 3 | 30 | 1800 | 146 |
| 19 | Q3T | 3 | 54 | 3240 | 176 |
| 20 | Q6T | 6 | 55 | 3300 | 230 |
| 21 | Hg | 3 | 62 | 3720 | 285 |
| 22 | OT | 3 | 72 | 4320 | 347 |
| 23 | Q9T | 9 | 80 | 4800 | 419 |
| 24 | DC | 0 | 120 | 7200 | 499 |
| 25 | SK | 7 | 270 | 16200 | 619 |
| 26 | SIT | 3 | 480 | 28800 | 889 |

Total 1369 min (22.8 h).

**RDMA order** (file order = run order, shortest first; cumulative start in minutes):

| # | group | members | wall min | ceiling s | starts at min |
| --- | --- | ---: | ---: | ---: | ---: |
| 1 | Q3R | 3 | 54 | 3240 | 0 |
| 2 | Q6R | 6 | 55 | 3300 | 54 |
| 3 | OR | 3 | 74 | 4440 | 109 |
| 4 | Q9R | 9 | 80 | 4800 | 183 |
| 5 | SIR | 3 | 480 | 28800 | 263 |

Total 743 min (12.4 h).

The hosts run in parallel, so the dry run takes the TCP host's time. Not yet run on any host: expect setup errors that these numbers do not include.

## Not verified

No group ran. The commands' flags were read in the scripts' argument parsers, not run (`--work`, `--rel`, `--root`, `--port`). The `proof` of OR and SIR (`transport rdma` in the output) is a guess at a line no product code prints. The `Q` row-to-gate mapping (`gates` column) is taken from the plan page's row text. Remaining gate: phase 2.
