# Candidate run driver (Task S6, Nov 24)

**Dry run of Nov 26: FAIL**, results in [candidate dry run](candidate-dry-run-20261126.md). The paragraph below is the
state of Nov 24, before it.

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
| `tests/test_candidate_run.py` | Plan check: every FIXED or VERIFY row (read with `scripts/check_k_register.py`) has exactly one line; no line names a missing group, recipe test, qualify gate or script; a tier-a row with only `G` and no test is refused; a Q cell needs gates (the driver refuses such a plan at start). Driver cases (verdicts asserted per row): pass, fail, missing command, NOTRUN by exit 3 and by verdict line, a FAIL line with exit 0, timeout (children killed), interrupt, Q gates and an absent gate, stale and failed `G`, a failure with no timing line, OVERBUDGET, wrong commit, a non-empty directory, `--combine` (missing directory, foreign commit, FAIL on one host and PASS on the other). |

A line for a row that is no longer FIXED or VERIFY may stay; a new FIXED or VERIFY row needs a line, or `make test` fails.

## Run a candidate

Host preconditions, exports, partial attempts, the K183/K198 disposition and the ior scaling step (D48): [operator instructions](candidate-run-instructions-20261130.md).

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

On the TCP host add `--copy-to COPY` (an absolute path outside `DIR` and outside Git, on another filesystem than `DIR` if the copy is to survive it): group `DC` copies the decoder check's output to `COPY/decoder` and verifies it there, and is NOTRUN without it; a `COPY/decoder` that exists is refused at start. On `fstor007` add `--transport rdma --rdma-dev mlx5_0 --rdma-ip <ipv4 of mlx5_0>` (both required; the driver also exports `EFS_RDMA_DEV`). Long runs go in `screen` (`SCREENDIR=$HOME/.screen`). `--rows` or `--groups` select. `--make-test DIR` answers recipe rows from a result when `G` is not run here; its `commit` file is the operator's word (when `G` runs here, the driver writes it).

```bash
python3 scripts/candidate_run.py --combine DIR1 DIR2 [--ignore DIR:GROUP] [--incomplete-ok]
```

**The combine rule (per check):** FAIL if any attempt has it FAIL; else NOTRUN if any attempt has it NOTRUN; else PASS. Every attempt writes every check of its rows to `results.tsv`; a check it did not run (a group of the other transport, a group not selected, a group not reached, G without a result) is written `key:SKIP`. SKIP counts for nothing: next to a PASS it is ignored, and a check that only has SKIP (or nothing left after `--ignore`) is NOTRUN, so a row never passes on fewer checks than the plan names. In the attempt itself a SKIP counts as NOTRUN for the row. A row is the worst of its checks (no check at all: NOTRUN). Every attempt (host, directory, verdict) is listed.

**Round-5 rules.**
- `--transport rdma` skips every tcp group (SKIP) and `--groups X` runs every group of every row naming X (so the other groups of those rows run too). A row not requested is not written at all; `--combine` prints a plan row no attempt lists as NOTRUN "in no attempt". `--ignore` on a group that passed is refused.
- SIGINT, SIGTERM, SIGHUP and SIGQUIT (one already ignored, as SIGHUP under `nohup`, stays ignored) stay blocked from before a group starts until its record is on disk. The driver looks for a pending one five times a second; it then kills the group, sweeps, writes the record and only then stops (the run is `interrupted`). No handler can skip the kill or the sweep, and an error in the wait still does both. The log is read afterwards in every case. A group that never got its record (the driver died) is read at `--combine --incomplete-ok` time for `VERDICT ... FAIL` lines, failed repetitions and qualify's `[ts] gate NAME FAIL` lines; such a FAIL cannot be ignored.
- A Q cell whose `run.json` is missing (qualify writes it only at the end) takes a gate's FAIL from the `[ts] gate NAME FAIL` line in its log. An RDMA gate that failed stays FAIL without the transport proof.
- G answers a test as PASS only when G finished; after a timeout or interrupt a partial result can still FAIL a test, never PASS it, and the note lists the `tmp/fail-*.log` files left in the tree.
- `--combine` checks every file `SHA256SUMS` lists, and every file `decoder/SHA256SUMS` lists when that one is listed: a partial or changed copy is refused. Without the `complete` marker (the driver may have written on after its last sums) every listed file must be there and only the tables must match. A process of another user (EPERM) is treated as gone and never signalled.


- **Refusals (nothing is printed as a result):** a directory that is missing, named twice, without `results.tsv` and `groups.tsv` matching its `SHA256SUMS`, with a listed file missing or changed (above), without the `complete` marker (the driver writes it last; `interrupted` is also refused), or that carries another commit or another hash of the plan and groups files.
- **`--incomplete-ok`** accepts an interrupted or crashed attempt and folds in, per row, what its `groups.tsv` recorded: a FAIL, or a group that was `started` with no record (NOTRUN, "started, no record").
- **`--ignore DIR:GROUP`** (repeatable): after reading its log, the operator leaves one inconclusive (NOTRUN) group of one attempt out; the table says "ignored by operator: DIR:GROUP, was NOTRUN (note)". A FAIL cannot be ignored (the table says so); a typo is an error.
- Before a group runs, `groups.tsv` gets a `started` line (and `results.tsv` is rewritten); the result replaces it.
- **What combine may mix:** attempts of different hosts and transports, and a second attempt of a group, all of one commit and one plan hash. It cannot mix a part of a batch label into a PASS: a label (and the whole batch for `*` rows) reads PASS in an attempt only when that attempt ran every repetition of it and its driver recorded the group, so a ceiling-cut NOTRUN is answered only by another attempt that ran the whole label. Without `--ignore` the cut keeps the row NOTRUN. Read the cut log before ignoring it: a repetition that hung is in it, and a later PASS does not explain it. An ignored cut plus a second attempt that ran only part of the label reads NOTRUN; combine does not refuse it (coordinator, Nov 27: that is fail-closed; a test pins it).

## What the driver does

- **Groups:** one `bash -c` per group in `SRC` with the ceiling `timeout_s`. On a timeout or one of those four signals it kills the group's whole process tree by parent links (SIGTERM, then SIGKILL; tests and `qualify.py` start their own sessions, which a process-group kill misses) and records FAIL TIMEOUT (an own-run batch with finished, unfailed repetitions: NOTRUN, the cut labels listed in the group note and as `CUT at the ceiling:` under the table; the run exits non-zero) or NOTRUN interrupted; the groups not reached are NOTRUN. After every group it then removes what the group left (found in the first starts of the dry run: a daemonized `efs-fuse` leaves the process tree): every `efs-fuse`, `efsd` or fault client that was not there before the group and names `--dir` or the run's own `TMPDIR` is killed by pid, and every FUSE mount below them is unmounted with `fusermount3 -u` (`-uz` if busy); each is a `LEFTOVER` line in the group's log. `TMPDIR` unset or `/tmp` is never used as such a root. `DIR/groups.tsv` has one line per group, logs are `DIR/logs/GROUP.log`.
- **Group verdict:** a line `VERDICT <name> FAIL` is FAIL whatever the exit code; otherwise exit 0 PASS, exit 3 or 77 NOTRUN, any other exit FAIL (127 is "command not found"). A NOTRUN verdict line (`VERDICT <name> NOTRUN`, a line starting `NOTRUN`, or `<label>: NOTRUN`) with exit 0 is NOTRUN; the word in prose is not. An RDMA batch (OR, SIR) with a repetition that does not show every member and mount on rdma, or the RDMA soak (SR) with a member or mount that does not, is NOTRUN (below). Refused at start: an `rdma` group without `proof` `@members`, an unknown `proof` value, and `@members` on a group the driver has no proof for (not a Q cell, batch or soak).
- **Rows:** worst of their checks; a row with no check is NOTRUN ("no evidence"); tier c is NOTRUN.
- **Batch rows, per repetition (coordinator, Nov 26):** a row on `OT`, `OR`, `SIT` or `SIR` is judged by the repetition labels the `reps` column of `scripts/candidate_plan.tsv` names for it (checks `OT/<label>`; `*` is the whole batch; `-` says no repetition answers). FAIL: one of its repetitions exited non-zero or printed a FAIL line. NOTRUN: one did not run in full (`planned.tsv`, which `run_cmds.sh` writes for every command file before the first repetition, against `results.tsv`), printed a NOTRUN line, or, in an RDMA batch, its own log does not show every member and mount on rdma. Else PASS. A batch cut at its ceiling with no failed repetition is NOTRUN, so a repetition that hung until the ceiling reads NOTRUN, not FAIL, and the run exits 1. With no repetition finished at the ceiling the batch is FAIL TIMEOUT and gets a `no row:` line. A driver that died in a batch leaves no PASS.
- **A failure that fails no row (coordinator, Nov 26):** a failed gate or repetition no row names, or a failed group with nothing more specific, gets its own line `no row: <key>` (FAIL) in the table, which fails the run and `--combine`.
- **Plan check:** a row naming a Q cell with no gate, or a batch with no repetition label or one its command files do not have, fails `tests/test_candidate_run.py`. One `-` exists, K043 on `OR` (`rdma-h04.cmds` has no k43 repetition; `scripts/evidence/task-gd/h/k43-rdma-variant.cmds` is not in the batch): K043 cannot pass until that is ruled.
- **`G`:** `make test-all` runs once through `scripts/make_test_summary.sh`, without `EFS_TRANSPORT` (found in the dry run: exported, `test_settings_listing` fails because the setting then reads as set by the environment); stale `timings.tsv` and `summary.txt` are deleted first. Each recipe test is looked up by whole word: failed in `timings.tsv` or listed as a failure in `summary.txt` is FAIL (also when it has no timing line), listed NOTRUN is NOTRUN, absent is NOTRUN, an OVERBUDGET test passes with "(OVERBUDGET)" in the reason. A failed or result-less `G` makes the recipe rows NOTRUN with that reason.
- **`Q` cells:** each row is answered from the gates the plan names for it in the cell's `run.json`; `qualify.py` exit 3 does not decide. A gate absent from `run.json` is NOTRUN.
- **Output:** `DIR/results.tsv` (with commit, host and the checks), `DIR/results.md`, `DIR/groups.tsv`, `DIR/SHA256SUMS` (those, `logs/` and `make-test/`, not the sub-drivers' stores), rewritten after every group and on interrupt. For `DC` the sums also cover `decoder/SHA256SUMS`, `summary.json` and `build.log`; `decoder/SHA256SUMS`, written by `decoder_check.py` when it ran to its end, covers everything in `decoder/` but `build/`. Exit 1 when a row is FAIL, a group was cut at its ceiling or the attempt was interrupted.

## How a failure reaches each group's exit code

| Group | Command, and where failure becomes the exit code |
| --- | --- |
| G | `scripts/make_test_summary.sh`: 0 PASS or COMPLETE, 1 a test failed, 3 INCOMPLETE; the rows use the per-test lines |
| DC | `scripts/decoder_check.py --jobs 26`: 1 if any target failed or ran past its duration plus 60 s; 77 (NOTRUN, nothing runs) on a host with fewer than 52 cores or without `--copy-to`. Then, after the check and under its own limit (`copy_s`, outside the 7,500 s ceiling: 60 s, the floor the coordinator set on the measured 1.25 s times three), the `copy` column runs [copy_decoder.sh](../../../scripts/evidence/s6/copy_decoder.sh): it copies the output (not `build/`) to `--copy-to` and verifies it against `decoder/SHA256SUMS`. Check PASS and copy verified (rc 0): PASS. Check PASS and the copy missing, failed (rc 1) or cut at `copy_s`: NOTRUN "evidence not copied". A copy that does not verify (rc 4): FAIL. A failed check stays FAIL whatever the copy does (coordinator, Nov 27). The driver itself reads any group with a `copy` command and no `--copy-to` as not copied, never PASS |
| Q3T to Q9R | `scripts/qualify.py run`: 0 PASS, 1 FAIL, 3 NOTRUN; rows use the gates in `run.json`. A gate of an RDMA cell needs the transport proof below, else it is NOTRUN |
| OT, OR | `scripts/evidence/x6/own_runs.sh`: 1 if any `.cmds` file failed; `run_cmds.sh`: 1 if any repetition's command exited non-zero. The per-command logs are also read for the verdict lines |
| Hg | `c1_one_host.py`'s exit; when it passed, `space_series.py`'s: 1 (and `VERDICT K17 FAIL reclaim PRODUCT`) when a member's garbage is above 4.1 GB, or the reclaim rule of Nov 27 (K017 section below) finds a rising ratio or garbage rising without the tree; 3 (NOTRUN) when the samples do not cover the last 30 min (K017 section below) |
| SC | ten runs of `tests/test_k38_shared_chunk_pressure.py --clients 2`, `exit 1` on the first non-zero (the test asserts on EIO and torn reads; not re-read here) |
| SANA, SANT | `tests/sanitizer_check.sh asan` and `tsan`, one group each: 1 on a failed run, 3 NOTRUN without the runtime. TCP on node9900: the script never reads `EFS_RDMA_DEV` and K049's `rdma_handler_alignment` needs no HCA |
| E3 | `tests/test_e3_catchup.py 3` and `5`: non-zero on a mismatch |
| SIT, SIR | `run_cmds.sh` over `tcp-h15.cmds`: each command's exit |
| SK | `scripts/soak.py`: non-zero when a check fails, 77 is a skip; tcp |
| SR | the same soak with `--transport rdma --rdma-dev {RDMA_DEV} --rdma-ip {RDMA_IP}` (D63): every member and mount must print its `transport rdma: rdma on <dev>` start line (kept in `transport.txt` of the soak output) or the run fails; `result.json` says the transport. Holds K015, K029, K043 with `OT`, `OR` and `SK` |
| Ha, Hb, Hc, Hd, He, Hg, Hh | `scripts/evidence/v1/common.py` `main`: 0 only when every `VERDICT` row passed, 1 otherwise, 3 NOTRUN without FUSE |
| K111 | `scripts/evidence/k111/second_kill.py --rounds 60`, 3 and 5 members: 1 unless every round ran, every write succeeded, no fsync stayed at EIO and **every readback matched** (a readback that fails with an errno is not a match) |
| K125 | `tests/live/append_failover.py`: its own `rc` |
| K106 | thirty runs of `tests/test_k106_halt_fsync_live.py`: PASS only for 30 of 30, FAIL with the count otherwise, NOTRUN when a run prints NOTRUN (no FUSE) |
| LF | two passes of six parallel copies of `scripts/evidence/k163/live_fence.py {SRC} 6` (72 fences), exit 1 if any failed; each copy exits 1 when any `raft-session fence` exits non-zero |
| RH | the four K164 and K166 scripts joined with `&&`: 0 no defect, 1 defect, 2 setup failure (FAIL here), `NOTRUN` without the fault client |
| PN | `scripts/evidence/k159/unconsumed_pin.py`: exits 1 when the other mount's rename, truncate or unlink of a pinned name is blocked or refused. **This is a different property from K159's invariant** (a rename over a name is atomic for a concurrent open), which `tests/test_k131_rename_open.py` in `G` covers; lease counts are reported, not asserted |
| RN | K165's three fault-build reproducers (`held_pin_truncate.py` in hold mode and `MODE=fail`, `split_drop.py`) and K167's `held_capture_open.py` (`K167H PASS`), joined with `&&`: exit 1 on a violation, 2 on a setup failure (both read as FAIL here), NOTRUN without FUSE |
| ML | `K161_SUITE=1 scripts/evidence/k161/mkdir_create_loop.py`: 1 on any failure |

## Foreign processes (wave 126)

Each group's log starts with `FOREIGN start HH:MM:SS efsd processes: N | pid etime args ... | load L` and ends with the same line `FOREIGN end ...`. Groups run one at a time, so at both moments every `efsd` on the host belongs to another session. A group that failed with a foreign `efsd` in either line, or a load far above the start line, is a disturbed group to repeat on a quiet host, not yet a defect. Only the two moments are seen: a process that started and ended inside the group is not.

## Ceilings

Each group's `timeout_s` has its source in the `ceiling_src` column of `scripts/candidate_groups.tsv`: an existing budget (`SC` 200 s = 10 x the 20 s of `tests/budgets.tsv:95`; `E3` 475 s = 200 + 275 s, lines 110 and 112), else the plan page's estimate in seconds. The plan's 8 h for SI is its own number: neither `run_cmds.sh` nor the `.cmds` file carries a deadline. A 600 s floor for single-script reproducers whose page time is seconds, and the guesses for `Hh` (3600), `K111` (7200) and `ML` (1800), are mine and marked so. A group over its ceiling is a FAIL (a cut batch with unfailed repetitions: NOTRUN and exit 1), never a longer wait.

**OT and OR (coordinator, Nov 26):** the dry run cut both batches (OT 92 repetitions all rc 0, k102-removed-inode and owed-harnesses not run; OR 71 finished, one failed, 9 not run). Each ceiling is the batch's measured repetition times, plus the repetitions not run estimated from the same harness measured elsewhere that night, plus 10 percent: OT 4,800 s, OR 5,650 s (`ceiling_src` has the figures). OT no longer repeats `owed-harnesses`: TCP runs the same five as groups Ha to He (K005, the only row naming OT for one of them, names Hb); OR keeps them, RDMA has no H groups. `rdma-k42-e2.cmds` kept its logs under a fixed Nov 9 artifact path (it read nothing from there); they now go to `$KEEP`, `DIR/or.keep/rdma-k42-e2/`. A second attempt of OT and OR goes in its own table.

## Findings for the plan page (not corrected here)

- **RDMA soak (resolved by D63, Nov 25).** `scripts/soak.py` used to clear every `EFS_*` variable and force `EFS_TRANSPORT=tcp`, so the plan page's `SK` row credited K015, K029 and K043 with an RDMA soak that did not exist. The user decided "Add RDMA soak" (D63): `scripts/soak.py --transport rdma --rdma-dev DEV --rdma-ip IP` (tcp stays the default and unchanged; both options are required for rdma and refused with tcp) starts the members and mounts with `EFS_TRANSPORT=rdma` and `EFS_RDMA_DEV`, fails the run at start unless every member and mount printed its `transport rdma: rdma on DEV` line, checks again after each node addition, restart and remount, and keeps the lines in `transport.txt`. Group `SR` runs it (fstor007, 4 h, same ceiling as `SK`); `SK` stays as the TCP soak. `--rdma-ip` is recorded in the result and not otherwise used: the soak's members listen on loopback endpoints. Not run: the 15 minute rehearsal over RDMA on fstor007 and over TCP on node9900 waits for a quiet host.
- **No RDMA mode in `SC`.** `tests/test_k38_shared_chunk_pressure.py` never selects a transport and no RDMA address is passed to its members, so the "tcp, then rdma" cell of K038, K040 and K153 (page line 36) cannot be shown by it; the group `SCR` was removed. K040 reads "TCP and RDMA" on the plan page and is now TCP only.
- **Reproducer exit codes before this round:** `live_fence.py`, `second_kill.py` and `unconsumed_pin.py` returned 0 whatever they saw; `live_fence.py` also ran one copy of six rounds, not six copies in parallel.
- **`qualify.py` exit 3** for a run with a NOTRUN gate (page line 44 had the risk the wrong way round).

## Where a K row's Reproducer and the plan differ (listed, not chosen)

| Row | K row says | The plan and driver run |
| --- | --- | --- |
| K106 | `tests/test_k106_inflight_live.py` and the halt-fsync gate | both: the recipe test in `G` and the group `K106` (`tests/test_k106_halt_fsync_live.py`); the row is the worst of them (coordinator, Nov 25) |
| K159 | `tests/test_k131_rename_open.py`, `tests/test_k159_lookup_pin.py`, `tests/test_k159_lookup_retry.py` | the three are recipe tests of the row; `PN` stays as one more check (coordinator, Nov 25) |
| K038 | `ior hard` rerun, two clients, no EIO: `--cases 8:2 --no-restart-scan` | group `Hi` runs exactly that (`Hh` keeps K018's default cases `4:1,36:9`); `SC` stays as a second check (coordinator, Nov 25) |
| K157 | E2 stop and start gate at 6 and 9 members and on RDMA; `qualify.py` 6 members `--gates d4-progress,posix-durability` | the whole `Q6T` cell runs and only its `d4-progress` and `posix-durability` gates answer the row; 9 members and RDMA are not requested for K157 |
| K163 | `live_fence.py`: 72 of 72 on the fix | `LF` runs two passes of six parallel copies of six rounds: 72 fences (coordinator, Nov 25) |
| K111 | 60 rounds at 3 and 5 members | `--rounds 60` at both (was 20) |
| K015, K029, K043 | RDMA soak | `SR` (D63) next to `SK` (TCP): the rows are credited with the RDMA soak only when its `transport.txt` shows every member on RDMA |
| K105 | a `candidate-gone` line observed in a run (or the next sighting explained), to show the new branch ran | **NOTRUN, tier c.** Absence of the line proves nothing and the member logs are mostly not under `DIR`; no group keeps them. Needs a group that keeps member logs and greps them |
| K049 | asan then tsan; reproducer `rdma_handler_alignment` in `make asan-check` and `make tsan-check` (a unit test, no HCA) | `SANA` and `SANT` are the row's checks and count for its verdict; that no RDMA host ran it stays a note (coordinator, Nov 25) |
| K016 | `test_frag_record`, `test_store_durability`, `test_store_gc`, `tests/test_get_integrity.py`; F4 `fragment-integrity` | those four are the row's recipe tests (in `G`); `Q3T` answers with `fragment-integrity`; `Q3R`, `Q6R`, `Q9R` answer with `e1-manifest` (coordinator, Nov 25) |
| OR, SIR | RDMA | History (superseded Nov 26 by the transport proof below): PASS only if the output shows an efsd member that started on RDMA: `efsd: transport rdma: rdma on <dev> (TCP carries setup)` (`src/common/rdma.c`, `efs_transport_startup`). **Corrected Nov 25:** earlier I wrote that efsd prints no transport line; it does, on stderr at start. It was lost because each repetition's member logs are in the repetition's `$T`, deleted before the group ends; `run_cmds.sh` now copies the unique transport lines (`MEMBER-TRANSPORT <n> efsd: transport ...`) into the repetition log before deleting `$T`, and the proof regex reads those. Per repetition (coordinator, Nov 25): a repetition that started members (`n*.log` present) and shows no `transport rdma: rdma on` line gets `NOTRUN: <label> rep <i> started members and none shows rdma` in its log, which makes the group NOTRUN. Every line of an rdma batch runs with `EFS_TRANSPORT=rdma`, so an efsd that cannot use RDMA refuses to start. Remaining weakness: a repetition passes if some member showed RDMA, not every member. **Corrected Nov 26:** the dry run showed RDMA for 4 of 72 `OR` repetitions: most harnesses delete their work directory before `run_cmds.sh` reads it, and `append_failover.py` and `k14_atomic_cluster.sh` name member logs `efsd-n<i>.log`, which it did not match. Now `tests/k33_daemons.py` `stop_all` prints the members' transport lines when `run_cmds.sh` sets `MEMBER_PROOF`, both log names are read, and `rdma-h14.cmds` keeps the k05 gate's directory (`K05_KEEP=1`). Not run on a host. `test_w130_dir_fault.py`, `test_dir_ops_busy.py` and `test_ao_readdir_live.py` set `EFS_TRANSPORT=tcp` themselves, so their `OR` repetitions stay NOTRUN (K006, K048, K050) until ruled |

## Transport proof of an RDMA claim (D63; review of Nov 26)

`proof` `@members` in the groups file. The line is the one `efs_transport_startup` prints at each start: `<efsd|efs-fuse>: transport rdma: rdma on <--rdma-dev>`. Any other transport line (tcp, `auto`, another device) fails the proof.

- **Q cells, per gate:** every member and mount that the cell's `cluster.json` names has its log in `o/loopback/` with that line and no other; every member and mount log the gate kept under `o/gates/<gate>/` (a cluster of its own) too; a gate whose `result.json` says transport tcp is not shown. Members are recognised by file name (`efsd*`, `efs-fuse*`, `n<i>`, `*mnt*`, `*fuse*`; qualify's numbered command logs are not members).
- **Batches, per repetition:** `run_cmds.sh` (from the logs under `$T`) and `tests/k33_daemons.py` `stop_all` (before the test deletes its directory) write `MEMBER-TRANSPORT <log> <line>` for every member and mount log and `MEMBER-TRANSPORT-NONE <log>` for one without a line, including a member a `k33_daemons` cluster declares that made no log at all. A repetition needs at least one member on rdma, no NONE line and no other transport line anywhere in its log.
- **The soak (`SR`):** `o/logs/` must hold `n<i>.log` for members 1 to 5 and every member the schedule in `o/result.json` adds, `mnt-0`, `mnt-1`, `mnt-final-0`, `mnt-final-1` and one `mnt-<v>-r*` log per scheduled client remount; each, and any other member or mount log there, shows that line and no other. Unit-tested on generated soak output, and the rule of commit `864959bdd` run read-only over the Nov 25 RDMA rehearsal output (`soak-rdma`, head `291f944e8`, 12 logs): shown on `mlx5_0`, refused for `mlx5_1`. No 4 h soak has run under it.
- **Limit:** only a `k33_daemons` cluster says which members it planned. A member that never made a log is not missed in the repetitions of `tests/live/append_failover.py` (`rdma-h01`), `k14_atomic_cluster.sh` (`rdma-h02`), `tests/live/gc_reclamation.py` (`rdma-h06`) and `k05_session_fence_gate.sh` (`rdma-h14`). Every other label of `OR` and `SIR` reaches a `k33_daemons` cluster (read in the source, not run).
- **Limit (soak):** that each member restart and client remount came up on RDMA rests on `soak.py`'s own assert (`prove_transport` after each one fails the run without the line). The driver's rule over the kept logs only sees that each holds an RDMA line and no other: a restart that printed nothing would pass it alone.
- **Limit:** a member whose log neither collector sees (another file name, or a harness that deletes its directory without `stop_all`) is not checked; a repetition with no member line at all is NOTRUN. A restart that died before printing leaves the earlier start's line.

A prototype of this rule (not the committed code), run read-only over the dry run's cells: every member log it found on the shared home for `Q3R`, `Q6R`, `Q9R` showed rdma, except that **gate `soak` of `Q3R` ran on TCP** (7 members and 5 mounts logged `transport tcp`), which the old device-only check could not see. No plan row asks that gate; that `qualify.py`'s soak gate ignores the cell's transport is a follow-up. One loopback member log per cell is over 50 MB, was not copied and was not read. The committed code has not been replayed over real logs. **Status: unit-tested and live over TCP only** (xorinox, Nov 27, commit `342469220`, review table below). How many `OR` repetitions the proof will pass is not known. Owed (coordinator, Nov 27): one live check of the committed code on fstor007, a single `Q3R` gate or one batch repetition with one member forced to tcp to see the refusal, in a slot after K171's window.

## Review of `e84822659` (independent, Nov 26): what changed

| item | change |
| --- | --- |
| test time | no ceiling waits out the wall clock (a 1 s ceiling is reached when the group's command writes to a fifo), one efsd stub per commit, no orphan holding the output open; 42 tests in about 10 s on the Mac, and 48 runs in six rounds of eight parallel copies all passed in 15 to 19 s (before: 34 tests in 19.5 s here, 112 s on the reviewer's load). On xorinox (16 CPU, Python 3.12.15, not a gate host) at `342469220`: three runs alone 4.4 to 4.6 s, eight in parallel all passed within 4.8 s. Found on the way, both fixed in the driver: a driver that died inside a group left SIGINT and SIGTERM blocked, so every later kill in the same process took 10 s; a stop request that arrived while a group was starting left its processes running |
| K017 reclaim | `Hg` runs `space_series.py` after a passed run (table above). Ceiling 3,720 -> 4,100 s: the passing 3,600 s run of Nov 27 on node9900 took 3,720 s, so the old ceiling left no time to judge the series; 3,720 s plus 10 percent (kept, coordinator, Nov 27: a ceiling equal to a passing run's time cuts every pass; it is not a product timeout). The reclaim rule changed on Nov 27 (below); the test cases are series labelled generated, plus a replay of that run's recorded series |
| K106 | quota justified, ceiling 1,300 s (above) |
| cut batch | exit 1, labels listed; combine rule above |
| RDMA proof | every member and mount (above). Live check on xorinox over TCP, same commit: `make efsd efs-fuse efs-mgmt tests/faults/efsd`, then `run_cmds.sh` over `tests/test_operator_workflows.py` (8 s, PASS) and `tests/test_k102_removed_inode_flush.py` (20 s, PASS): each log holds a `MEMBER-TRANSPORT` line for every member and mount log, no `-NONE`, and the driver's repetition rule reads them as not RDMA (`transport tcp`); no daemon, mount or work directory left |
| untested rules | tests for "a batch the driver died in passes nothing" and "a cell cut at its ceiling is FAIL whatever run.json says" |
| smaller | groups file comment; a row naming a Q cell without a gate or a batch without a repetition is refused at start; `DC` output sealed by the driver and copied and verified by [copy_attempt.sh](../../../scripts/evidence/s6/copy_attempt.sh) (superseded: see the second review below; `after_dry_run.sh`, a one-time script, keeps its own); `dry_run_host.sh` refuses an existing `TMPDIR` |

Ceiling sources (`ceiling_src` has the same figures): `Q3T` 5,700 s from a passing 4,746 s run; `Q6T` 3,700 s from a passing 3,098 s run; `Q3R` 5,700 s from a 5,284 s run whose `d4-progress` gate failed (**no passing whole run exists**; 8 percent margin); `OT` and `OR` from the finished repetitions of the cut batches plus estimates (**no whole passing batch exists**); `DC` from the script's own minimum (no finished run then; it passed on node9900 on Nov 27 in 7,224 s, [dry-run page](candidate-dry-run-20261126.md)); `Hg` 4,100 s from the passing 3,720 s run of Nov 27 (row above).

## Second review (`e84822659..bb236ee61`, Nov 27): what changed

| item | change |
| --- | --- |
| a sparse window passed | coverage rule and dropped-sample count (K017 section below); tests: the reviewer's sparse series, a gap, 39 samples, empty ends, a member with only `-`, two members |
| a late step was under-read | second measure, first against last 120 s (K017 section below); tests at 30 s and at the recorded 43 s cadence, and one inside the stated blind spot |
| RDMA proof for the soak, unknown proof | `SR` has `proof` `@members` and the member check; the refusals at start (above) |
| `DC` PASS without a copy | the copy and its check are part of the group's command; `--combine` verifies every listed file |
| signals | blocked from group start to record; polled (above) |
| smaller | `ceiling_src` of `G`, `SK`, `SR`, `SIT`, `SIR` says no passing whole run exists yet, `LF`, `Q6R`, `Q9R` cite their passing dry-run walls (no `timeout_s` changed); the `K106` row of the order table; a declared member without a log fails the proof |

Every new rule was removed in turn and a test failed. 48 tests: about 12 s on the Mac (Python 3.15.2 and 3.9.6); on
xorinox (Linux, 16 CPU, Python 3.12.15, not a gate host) three runs of 47 tests (the head before the last test) at 6.3 s each. The first xorinox run, on an archive
tree, failed one test that assumed a Git checkout; fixed. Live over TCP on xorinox, tree of commit `6bebbfa60`:
`make efsd efs-fuse efs-mgmt tests/faults/efsd`, then `run_cmds.sh` over `tests/test_operator_workflows.py` (9 s, PASS)
and `tests/test_k102_removed_inode_flush.py` (20 s, PASS): 5 and 10 `MEMBER-TRANSPORT` lines, no `-NONE`, so declared
members all had logs there; no process or mount of this run left. Another session's K106 runs were on that host at the
same time. Eight copies in parallel on the Mac, three rounds on each Python: all passed within 20 s (budget 30 s;
before this round 15 to 19 s). `SIR`'s command file (`tcp-h15.cmds`) starts every member its two harnesses declare (read,
not run). Not run: a soak, an RDMA host, the `DC` group, the new sampler cadence on a cluster.

## Third review (`510b79707`, Nov 27): what changed

| item | change |
| --- | --- |
| duplicate rows filled the 40; any 3 members | distinct sample times are counted; the members must be exactly `--members` (1,2,3) |
| an early step, or a rise from the window's start, passed | the rise is measured from a baseline before the window (K017 section below); tests for both, and the late-60 s limit kept |
| `DC` copy | own `copy` and `copy_s` columns and four outcomes (table above), one test each; the copy script says 1 (not copied) or 4 (does not verify) |
| SIGHUP, SIGQUIT left children running | both stop a run like SIGTERM |
| sampler | monotonic clock; a slow round skips ticks (K017 section below), tested on a stub clock |
| RDMA cell proof chosen by name | chosen by the group's transport column |
| soak restarts; harnesses without a member list | stated as limits (transport proof section) |
| `after_dry_run.sh` | deleted: groups `Hg` and `DC` do its work |

52 driver tests pass on the Mac (Python 3.15.2 and 3.9.6) and on node9900 (Linux, Python 3.9.25, 06:59:51Z to 07:00:54Z
Nov 27, beside the K017 campaign below). The new rules were removed one at a time and a test failed; the `nohup` rule can
only be told apart on Linux, where the first test of it did not (fixed, checked there). No soak, RDMA host, `DC` group
under the new copy limit, or cluster run of the new sampler.

## Phase 2 commands (prepared, not run)

The dry run is built from this branch's head, not from a wave: the product is devel `<commit>` and the driver is `<branch head>`; both commits are filled in at the start signal, after merging the then-current devel.

**Scope of the dry run (coordinator, Nov 25).** `--skip SK,SR,SIT,SIR` leaves out the 4 hour soaks (TCP `SK`, RDMA `SR`) and the two 8 hour stalled-follower runs; those go once, on the final candidate (D60 question 4). The dry run finds broken commands and failing rows. TCP is about 11.7 h, RDMA about 4.7 h. Rows that depend only on these groups (K022, K108, K109, K113) read NOTRUN with every check SKIP in the dry run, reason "skipped in this attempt: SK,SIT,SIR" (coordinator: no separate SKIP row verdict); K015, K029 and K043 lose their SK and SR checks (SKIP) and keep OT and OR. Their Owed lines ask for an RDMA soak: the user decided to add one (D63), group `SR`.

**Host facts (coordinator, probed read-only Nov 25).** Both hosts have `/dev/fuse`, `/usr/bin/fusermount3`, Python 3.9.25 and ior at `$HOME/efs-tools/ior-4.0.0/bin/ior` (shared home); fstor007 has valgrind, node9900 does not (no group needs it). `efs-fuse` is built only with libfuse from a prefix: `EFS_FUSE_PREFIX=/data1/efs/deps/libfuse` on node9900 (read-only use), `EFS_FUSE_PREFIX=/tmp/efs-merge117-fuse` on fstor007 (leave that directory alone). `TMPDIR=/tmp/efs-s6-tmp`. Build with `EFS_GIT_ID=<full sha>` so the identity gate matches. The RDMA address on fstor007 is 172.16.4.127 (netdev `ibp33s0f0` behind `mlx5_0`).

**How each host runs it (corrected Nov 25 and 26 after two stopped starts).** [`scripts/evidence/s6/dry_run_host.sh`](../../../scripts/evidence/s6/dry_run_host.sh) builds `SRC` and the `EFS_FAULTS=1` tree from a base archive (`git archive` of the devel commit, on the shared home) plus a gzipped `git diff --binary BASE HEAD -- . ':!graphify-out'`, then runs one attempt and copies logs and tables to the shared home. The earlier commands on this page were wrong in four ways: `--dir` was on the NFS home, where `efsd` refuses a store (`storage: incompatible, busy or corrupt root`); `SRC` was built without `tests/faults/efsd`, which K125, PN, SC, E3 and the Q cells start from it; the build set no `EFS_GIT_DESCRIBE`, which is the identity `efsd --version` reports and the driver checks; and `EFS_FUSE_PREFIX` was not exported to the driver, whose `G` group rebuilds.

```bash
# node9900 (fstor007: tcp -> rdma, EFS_FUSE_PREFIX=/tmp/efs-merge117-fuse RDMA_DEV=mlx5_0 RDMA_IP=172.16.4.127, screen s6-rdma)
A=$HOME/efs-artifacts/s6-20261124
SCREENDIR=$HOME/.screen screen -dmS s6-tcp bash -c "EFS_FUSE_PREFIX=/data1/efs/deps/libfuse BRANCH=BRANCH bash $A/dry_run_host.sh tcp SHA $HOME/efs-base-6ede10a1e.tar.gz $A/driver.patch.gz $A > $A/tcp-script.out 2>&1"
# afterwards, with both directories copied back (SHA256SUMS first)
python3 scripts/candidate_run.py --combine tcp rdma --plan scripts/candidate_plan.tsv
```

Group order and expected wall time (the order of `candidate_groups.tsv`, shortest first; `Hh` and `Hi` sit after the groups under 25 min so a hang costs the least):

**TCP order** (file order = run order; start in minutes from the beginning):

| # | group | members | wall min | ceiling s | starts at min |
| --- | --- | ---: | ---: | ---: | ---: |
| 1 | Ha | 3 | 1 | 600 | 0 |
| 2 | Hb | 3 | 1 | 600 | 1 |
| 3 | Hc | 3 | 1 | 600 | 2 |
| 4 | He | 3 | 1 | 600 | 3 |
| 5 | Hd | 3 | 2 | 600 | 4 |
| 6 | K125 | 3 | 3 | 600 | 6 |
| 7 | PN | 3 | 3 | 600 | 9 |
| 8 | RH | 3 | 5 | 600 | 12 |
| 9 | SC | 3 | 10 | 200 | 17 |
| 10 | E3 | 5 | 10 | 475 | 27 |
| 11 | RN | 3 | 10 | 600 | 37 |
| 12 | SANA | 0 | 10 | 900 | 47 |
| 13 | SANT | 0 | 15 | 1200 | 57 |
| 14 | Hh | 3 | 0 | 3600 | 72 |
| 15 | Hi | 3 | 0 | 3600 | 72 |
| 16 | G | 3 | 30 | 1800 | 72 |
| 17 | K111 | 5 | 30 | 7200 | 102 |
| 18 | ML | 3 | 30 | 1800 | 132 |
| 19 | K106 | 3 | 32 | 1300 | 162 |
| 20 | LF | 4 | 40 | 2400 | 194 |
| 21 | Q6T | 6 | 52 | 3700 | 234 |
| 22 | Hg | 3 | 62 | 4100 | 286 |
| 23 | OT | 3 | 73 | 4800 | 348 |
| 24 | Q3T | 3 | 79 | 5700 | 421 |
| 25 | Q9T | 9 | 80 | 4800 | 500 |
| 26 | DC | 0 | 120 | 7500 | 580 |

Wall and start times are the dry run's plan (`DC` is now estimated at 125 min); the ceilings are the current groups file. Total 700 min (11.7 h); the dry run of Nov 25 ran `SAN` as one group, 18 min, ceiling 1,080 s, too short; coordinator, Nov 26); Hh and Hi are unmeasured and counted as 0.

**RDMA order** (file order = run order; start in minutes from the beginning):

| # | group | members | wall min | ceiling s | starts at min |
| --- | --- | ---: | ---: | ---: | ---: |
| 1 | Q6R | 6 | 55 | 3300 | 0 |
| 2 | Q3R | 3 | 75 | 5700 | 55 |
| 3 | Q9R | 9 | 80 | 4800 | 130 |
| 4 | OR | 3 | 86 | 5650 | 210 |

Total 296 min (4.9 h); Hh and Hi are unmeasured and counted as 0.

The hosts run in parallel, so the dry run takes the TCP host's time. Not yet run on any host: expect setup errors that these numbers do not include.

**K106's "4 of 30" and the group (coordinator, Nov 25).** The count comes from `docs/status/2026-11/k106-halt-fsync-20261112.md` (round 5, Nov 12, lines 254 and 279): `tests/test_k106_halt_fsync_live.py` failed 4 of 30 on devel `8e639ae86` (wave 89) and 4 of 30 on the round-5 branch, a different tree from the fix. The plan page of Nov 24 (lines 45, 152, 261) carries it as "still fails 4 of 30 on the fixed tree". The fix that closes the row is Z2's `ad5ebe700` (Nov 22, wave 115); its page `k106-inflight-halt-z2-20261122.md` reports DATA_COMMIT waiting 6.0 s in 3 of 3 runs and gives no 30-run count for the halt-fsync test. No measurement of that test exists on the fixed tree, so the group `K106` runs it thirty times: each run's rc and seconds are in the log (the output of a failing run too), PASS means 30 of 30 and its reason says so (`VERDICT K106 PASS 30 of 30`), otherwise FAIL with the count (`27 of 30`); a run that prints NOTRUN stops the group as NOTRUN. This run decides whether K106 stays VERIFY. **Quota (coordinator, Nov 26):** `K106_QUOTA=16G`, the value the [K106 row](../k/K106.md)'s reproducer names. It is needed on this host: in the second stopped start (node9900, `dade73e1d`, default 1 GiB per member) 18 of 19 runs failed and 17 of those 18 carried errno 28, the fixture filling (runs stopping near 32,780 operations: about 8,200 files of 256 KiB, 2 GiB logical), which is not the row. With 16 GiB (dry run, 30 runs) 25 passed and the 5 failures carry no errno 28. **Ceiling:** 1,300 s = 30 x 39 s, the slowest of those 25 passing runs (36 to 39 s; the whole group 1,125 s), plus 10 percent. The 2,400 s set before came from failing 1 GiB runs and is withdrawn.

## Lines for the other sessions (send at the start signal, N = the start time)

- node9900 is in the candidate dry run (TCP) from the start signal for about 11.7 hours (plan time 700 min, growing if a group is repeated). No other efsd, no build under `/tmp/efs-s6-tmp`, no test there until I say it is free.
- fstor007 is in the candidate dry run (RDMA, `--skip SK,SR,SIT,SIR`) from the start signal for about 4.9 hours (plan time 296 min). Same rule. I say "fstor007 is free" when the RDMA run ends; the node9900 run goes on after that.

## D63 rehearsals (Nov 25, head `291f944e8`)

Purpose: prove `scripts/soak.py --transport` with the 15 minute `rehearsal` profile before the candidate; not endurance evidence. Build: `EFS_GIT_ID=<sha> make efs-mgmt efs-fuse tests/faults/efsd` (13 s), `TMPDIR=/tmp/efs-s6-tmp`, `git archive` tree under `/tmp/efs-s6-src` (deleted afterwards). Command: `python3 scripts/soak.py --work W --out O --seconds 900 --profile rehearsal --source SHA [--transport rdma --rdma-dev mlx5_0 --rdma-ip 172.16.4.127]`. Raw output (not in Git): `~/efs-artifacts/s6-20261124/` on each host with a `SHA256SUMS` file.

| run | host | verdict | wall | notes |
| --- | --- | --- | --- | --- |
| RDMA try 1 | fstor007 | FAIL at the transport proof | 1 min | my regex expected `efsd:` at the line start; the daemons' lines carry a timestamp (the lines were there on all five nodes). Fixed in `291f944e8`; kept as `soak-rdma-try1` |
| RDMA | fstor007 | **PASS** | 1,075 s | `transport.txt`: 18 lines, all `rdma on mlx5_0` (nodes 1 to 5 at start and after each restart, nodes 6 and 7 when added, five mounts); result `transport` `rdma`; 9 events, 512 files; RSS NOTRUN (rehearsal profile); RDMA-only member log lines: `efs: RDMA transport up segmented-v1 on mlx5_0 qpn=...` (615 in node 1's log) and `efs: RDMA counters ...` with `stalls=0` |
| TCP control try 1 | node9900 | FAIL, host not quiet | 213 s | the soak's quiet-host monitor stopped it: K170's `/tmp/efs-k170-f/efsd` members started during the run (a scheduling slip, not a product result). Kept as `soak-tcp-try1` |
| TCP control | node9900 | **PASS** | 1,054 s | head `c2f08fd0b`; same 9 events and 512 files as the RDMA run; result `transport` `tcp`, scope "one physical host, TCP, ..."; no `transport.txt` (tcp proves nothing), no `RDMA` line in the member logs, `efsd: transport tcp (EFS_TRANSPORT=tcp)` once per member start; RSS NOTRUN (rehearsal profile). Raw output `soak-tcp` (28 files, SHA256SUMS) |

## K017 rerun: quota and reclaim rule (set Nov 26, before the run)

Run on Nov 27: [result](candidate-dry-run-20261126.md) (harness PASS; the reclaim rule below, set before the run, read it as still climbing and was **replaced after the run**; under the replacement it is not a finding).

The Nov 26 dry run's Hg group refused writes on quota from about 3100 s at 1 GiB per member, so K017 FAILs in that
table (K017 verdict unchanged by anything below). One rerun on node9900 after the TCP half, own result:

```bash
python3 scripts/evidence/k17/c1_one_host.py --seconds 150 --work W-smoke
```

```bash
python3 scripts/evidence/k17/c1_one_host.py --seconds 3600 --work W
```

```bash
python3 scripts/evidence/k17/space_series.py W/out/space.tsv
```

* Quota 6 GiB per member (`--quota`, the harness docstring holds the calculation): up to 1.24 GB live per member at
  3600 s plus two 60 s compaction periods at 34 MB/s (4.1 GB) = 5.34 GB, plus about 20 %. Set once, one run.
* The 150 s smoke must show the quota line in `n1.log`, numeric `data_bytes` for three members, non-zero tree bytes
  and `VERDICT K17 PASS`.
* Reclaim ([space_series.py](../../../scripts/evidence/k17/space_series.py)): garbage = `data_bytes` minus half the
  tree bytes, per member. Product finding, even on a pass: garbage above 4.1 GB, or a line fitted over the last 30 min
  rising more than 10 % of that window's median. Otherwise the fixture explains the Nov 26 refusal. Report min, median
  and max per 10 min. A quota refusal at 6 GiB ends it: send the series, no second quota.

**Reclaim rule since Nov 27 (coordinator; replaces the last bullet above, after the run).** That rule is ill-posed for
this workload: its live data grows for the whole run, so garbage that follows live data read as climbing.
`space_series.py` now says PRODUCT (exit 1) when, on any member, garbage is above 4.1 GB; or garbage over half the tree
bytes (the ratio) rose over the last 30 min by more than 10 % of its value; or garbage rose by more than 10 % over the
last 30 min while the tree bytes did not grow (1 % at most). "Rose" is the change of the line fitted over those 30 min,
"its value" the window's median (the same measure as before). Garbage that rises with a growing tree and no such rise of
the ratio is printed, not a finding.

**Two measures and a coverage rule (second and third review and a ruling after it, Nov 27, after the rerun).** The
change over the last 30 min is judged by the fitted line (above) **and** by the median of the load's last 120 s less the
median of a baseline, against the baseline: the samples of the 180 s up to the window's start, else the last sample
before that. (Until the third review the baseline was the window's first 120 s, which a +20 % step in the window's first
45 s, or a straight 10.5 % rise from its start, passed.) Either measure finds, so a 15 % step in the last 3 minutes under
a flat tree is a finding (the line alone reads it as about 8 %).

**Known limits.** The compared end stays 120 s (two compaction periods), although the coverage ends are 180 s: read over
180 s, a straight 10.5 % rise from the window's start is 9.98 % and passes. 120 s was chosen after looking at one
recorded run, whose ratio moves by +8.7 % between single end samples and −2.4 % between 120 s ends; no second run has
tested the choice. At the 60 s cadence a step that begins in about the last 90 s of the load may not be seen (it moves
at most one of the two or three samples compared). A straight rise that begins at the window's start is measured at about
95 % of its size, so one under about 10.6 % can pass. If no sample falls in the last 120 s, the last sample is compared.
The 4.1 GB bound applies in every case.

**Coverage.** The members sampled must be exactly 1, 2 and 3 (`--members`), each with at least 20 sample times in the
last 30 min (a time written twice counts once; a 60 s sampler gives 30), no gap over 5 min counting the window's edges,
2 samples in each 180 s end and one in the 5 min up to the window's start; else INCOMPLETE (exit 3, NOTRUN), never exit
0. A finding of a covered member, or the broken bound, still reads PRODUCT. Dropped samples (`data_bytes` `-`:
`gc-status` timed out) are counted and printed.

**Sampler (coordinator, Nov 27: 30 s did not fit rounds of 10 to 13 s, which would walk the mount under test about 40 %
of the time).** `c1_one_host.py` samples at multiples of 60 s on the monotonic clock (`space_series.each_tick`); a round
(tree walk on mount A plus three `gc-status`) that ends past ticks skips them, and the next is the first multiple at
least 15 s after it ended: **a round over 45 s skips a tick.** **What makes the series incomplete:** every round between
45 and 105 s gives one sample per 120 s, 15 or 16 in the window; 11 or more of the window's 30 ticks lost (to rounds
over 45 s or to `gc-status` timeouts) leaves under 20; two of the three ticks lost in an end, or a round of about
5 min, does too. Each row of `space.tsv` carries `round_s`, what its round took, and `space_series.py` prints the median
and longest. In the Nov 27 series on node9900 the interval was 40 to 43 s in the window with a 30 s sleep between
rounds, so rounds of about 10 to 13 s. Tested on a stub clock and a stub cluster; this schedule has not run on a real
cluster. Replay of that recorded series (30 s cadence) under the current rules: exit 0, FIXTURE (ratio −0.003 fitted,
−0.044 from the baseline to the last 120 s; garbage +28 % there with the tree +32 %).

**K017 criterion since Nov 27 (coordinator, the row's Owed item; changed after the rerun).** `c1_one_host.py` passes when
both workers exit 0 with `errors=0 mismatch=0 verified_bad=0`, the cross-check is clean, and no mount or member log,
read after the unmounts, holds `publish-stalled`, `flush-meta`, `report-stuck`, `report-no-progress`, `report-loop`,
`report-sync-fail` or `report-slot-timeout` (the last two added later on Nov 27, coordinator).
`pub-stale` refusals are printed per member and per `why`, with no limit: each is the designed STALE answer, which the
client replays. **Known gap:** nothing ties one refusal to the final result of its publication (no publication id on the
server line, no client line for success after STALE). Tested over the real harness with a stub cluster and one generated
line of each kind.

**One 150 s run of that harness on xorinox (Nov 27): FAIL, on a criterion the change did not touch.** Tested: product
devel `19bdc27db` (the branch changes no source), tree of commit `4903c2967`, 16 CPU, TCP, quota 6G. Product, host and
build all differ from the node9900 rerun (`EFS_FAULTS=1` tree of `6ede10a1e`), so this does not show that the new
harness fails where the old one passed; the 43 driver tests passed there in 5.1 s. All five counts 0, `pub-stale` n1 2 (`image-base`), A PASS, cross-check clean; **B `verified_bad=2`** in its
final pass (one file read 0 bytes, one 1,435,910 bytes matching no version), `mismatch=0`, 10 earlier reads settled on
re-read. B's final pass reads each file once, without the re-read its running readers use
([w125_concurrent.py](../../../scripts/evidence/w125/w125_concurrent.py), `final_verify` against `remote_check`), and
B started late and runs shorter, so both stop together: B's result was written 2.8 s before A's, while A's last
modifications may still have been in flight. **Whether these two reads are that race in the check or a product read
error is not shown:** the harness passes no `--mismatch-dir`, so the bytes of the two reads were not saved
(`saved=0`). If it is the check's race, `Hg` can fail on any product. One run, with the check as it was; changed
afterwards (below). Kept for an open investigation: xorinox `~/efs-s6-k17-xorinox-20261127/` (stores, logs,
identity; 301 MB; `SHA256SUMS` sha256 `7a424213…`). Full sum:
`7a4242131ac77e3300b3e28719e399d494a4889412e544b44e8ec4a648d34dff`. Command, in a tree of that commit after
`make efsd efs-fuse efs-mgmt tests/faults/efsd`: `python3 scripts/evidence/k17/c1_one_host.py --seconds 150 --work W`.

**B's final verification (since Nov 27, coordinator).** At commit `510b79707` nothing orders B's final reads after A's
last write: `c1_one_host.py` lines 97-103 start A for N s and B 60 s later for N-60 s, line 104 waits only after each has
run its own final verify; `w125_concurrent.py` lines 605-610 go from the client's own timer to `final_verify`, and lines
560-578 read each file once, with no lock and no re-read (the running readers re-read three times, lines 337-367). A
never calls fsync; its `close()` is the publication point (lines 408-431). So the check could read a file A was still
modifying. Now:

* A writes one line per modification (name, version, operation, ok, start, end; `--writes-log`). The harness waits for
  A's process to exit and only then renames that file to `out/a.stopped`.
* B's final verification starts only once A has exited: it waits on a pipe the harness closes after putting `a.stopped`
  in place (`--writer-done`, `--writer-gone-fd`; an event, no poll, since later on Nov 27, after the campaign's binaries
  and harness were built, which poll for the file). Without it after 600 s it is not run and counts one `verified_bad`.
* Every final read matching no version is `verified_bad`. It is read once more and printed with both readings:
  `BAD-HEALED` (the second read is exactly A's last successful version) or `BAD-STAYS` (anything else).
* A running reader's mismatch that settled on a version is printed as `TRANSIENT` and counted
  (`transient_while_writer_wrote`); one on a read begun after A had exited is a mismatch. One that never settles is a
  mismatch, as before.
* Every mismatching read of both clients keeps its bytes (`out/mismatch-a`, `out/mismatch-b`; `--save-cap 10000`, an
  overflow prints `SAVE-CAP`). After both ended, each such file is read from a fresh mount on member 3 into
  `out/settled`.
* `--no-reread` runs the earlier check (B verifies on its own timer, one read), with the same logs and bytes.
* No sync is added: `close()` is the contract under test. A first-pass read that matches **any** version still passes, as
  before, so a stale but whole version is not seen by client B.

Tested: the w125 self-tests (a generated case per rule) and the harness with a stub cluster, on the Mac. No run over a
product with this change yet.

## K017 check on two sources (node9900, after DC; set Nov 27, before the runs)

Coordinator: settle by content whether the xorinox `verified_bad=2` is the check's race or a product read error. Devel
`19bdc27db` and `6ede10a1e` (the source of the 3,600 s runs; without `ced200c52`, `fd00ab623`, `7aed33063`), each with the
same `scripts/evidence/k17` and `w125` of this branch, built as the failing xorinox run was (plain make; node9900 has 192
CPUs, xorinox 16).

* **First, the kept xorinox stores** (result below): [k17_replay.py](../../../scripts/evidence/s6/k17_replay.py) starts a cluster on a
  copy of them with the `19bdc27db` build and reads `w3/d002/f000302` and `w0/d001/f000401` from a fresh mount. That run
  saved no bytes of the two bad reads, so only the settled content can be judged. A file equal to no version stops
  everything.
* **Then**, per source, alternating, 10 runs of 150 s with the earlier check (`--no-reread`), then 10 with B verifying
  after A exited; TCP, quota 6G. A run with nothing wrong and no saved read is deleted; any other keeps stores and logs.
* **Classifier** ([k17_ab_report.py](../../../scripts/evidence/s6/k17_ab_report.py)): each saved read is cut into the
  product's 128 KiB chunks, each labelled against version k (the highest whose modification had begun when the read ended)
  and k-1, by prefix: `k`, `k-1`, `both` (equal to both), `zeros`, `OTHER`; rolled up per 1 MiB `write(2)` block of the
  harness, where a block holding more than one of k, k-1 and zeros is `mixed`. The coordinator asked for the write block;
  a 1 MiB block of a rewrite in flight can hold several chunks of different age, so the finer cut decides, and cannot hide
  foreign bytes. An `OTHER` chunk is shown again in 4 KiB pieces.
* **Truncate in flight** (coordinator, Nov 27, provisional, set after the series first stopped: an in-flight state for
  the harness; whether the product may show it at all is a contract question the coordinator takes to the user and
  records in a row). A class of its own when the read is version k's bytes followed by zeros up to k-1's length, k is a
  `shrink` whose window overlaps the read's, and the re-read or the settled content is k; the chunk holding the cut is
  then labelled `k+zeros`. The window is the writes log's, A's `open` start to `close` end: the `ftruncate`'s own start
  is not logged, so an overlap with that call is not shown. Neither is the read's end: its window runs to when its bytes
  were saved. A `zeros` chunk where k-1 had data is `OTHER` unless a truncate of k (shrink or rewrite) is in flight.
* **The series stops** at an `OTHER` chunk, at settled content that is not A's last successful version (deleted files
  excepted), at a `BAD-STAYS`, or at a mismatch client A reads on its own files. A `BAD-HEALED` does not stop it.
* No failure of the earlier check in 20 runs would mean not reproduced on this host, not a rate, and the other 20 would
  then settle nothing.

[k17_ab.sh](../../../scripts/evidence/s6/k17_ab.sh) runs all of it. `DIR` is on the host's local disk and holds the two
archives and, under `xroot/`, the copy of the kept stores (`xroot/w/k17/n1..n3`, checked against that copy's
`SHA256SUMS`). `COMMIT` is the branch commit the harness is taken from (recorded with the result).

```bash
git archive 19bdc27db -- . ':(exclude)scripts/evidence/k17' ':(exclude)scripts/evidence/w125' | tar -x -C NEW && git archive COMMIT scripts/evidence/k17 scripts/evidence/w125 | tar -x -C NEW && COPYFILE_DISABLE=1 tar -czf new.tar.gz -C NEW .
```

(the same for `6ede10a1e` as `old.tar.gz`)

```bash
EFS_FUSE_PREFIX=/data1/efs/deps/libfuse EDELETE=$HOME/bin/edelete NEW_SHA=19bdc27db OLD_SHA=6ede10a1e bash k17_ab.sh DIR 10 150
```

Tested before the runs: both scripts' `--self-check`, and `k17_ab.sh` once on the Mac over a stub tree without stores
(order, phases, stop, used-DIR refusal). The replay runs on a real cluster for the first time in the campaign.

**Replay result (Nov 27, 06:57:14Z, node9900, `19bdc27db` build, on a copy of the stores; 10,880 files checked against
the copy's sums first).** The final content of `w3/d002/f000302` equals version 5 (1,435,910 bytes) and that of
`w0/d001/f000401` equals version 4 (2 bytes; the failing read was 0 bytes). By the coordinator's rule the two bad reads
were transient. Whether these are the writer's **last** versions cannot be checked: that run kept no writes log. The
campaign's runs keep it.

**Campaign result (K017; Nov 27, node9900): ran to its end, 40 of 40 runs, K017 harness PASS in every one. The earlier
check's failure was not reproduced** in the 20 runs with that check, so by the rule above this is not reproduced on this
host: no rate, no difference between the sources, and the 20 runs with the new check settle nothing about it. Verdict on
the question "race of the check or product read error": the replay (both xorinox files hold a version) is the evidence;
this campaign adds none.

- **Course:** 06:57:14Z to 07:11:12Z, five runs, stopped by the series' own rule (below); resumed 07:20:02Z with the
  class above (`k17_ab.sh` with `RESUME=1`: the same binaries, checked against `identity.txt`) and ended
  `COMPLETE` at 09:00:40Z. The five earlier runs were reclassified from their kept files into `reclass.txt`;
  `results.txt` was left as it was. node9900 refused new connections from about 09:00Z to about 09:08Z (cause not
  known); the series ran in `screen` and its last line is 09:00:40Z.
- **What ran:** node9900 (192 CPUs), TCP, quota 6G, 150 s per run, one run at a time; harness of `87665fb95` for all 40
  over `19bdc27db` (`efsd` `140da27f…`, `efs-fuse` `077039a2…`) and over `6ede10a1e` (`efsd` `79a0a15c…`, `efs-fuse`
  `3734e353…`); classifier and resumed driver of `50c90635c`. Command: the `k17_ab.sh` line above. Beside the first runs:
  this session's driver tests, 06:59:51Z to 07:00:54Z and 07:07:00Z to 07:07:24Z. Other accounts' load was not recorded.

| | `19bdc27db`, earlier check | `6ede10a1e`, earlier check | `19bdc27db`, after A exited | `6ede10a1e`, after A exited |
| --- | ---: | ---: | ---: | ---: |
| runs / K017 harness PASS | 10 / 10 | 10 / 10 | 10 / 10 | 10 / 10 |
| A `verified_bad` and `mismatch` | 0 | 0 | 0 | 0 |
| B `verified_bad` (final reads) | 0 | 0 | 0 | 0 |
| `BAD-HEALED` / `BAD-STAYS` | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| saved mismatching reads (all B, running) | 82 | 64 | 78 | 71 |
| re-read settled on a version / file gone | 72 / 10 | 62 / 2 | 66 / 12 | 65 / 6 |
| rewrite in flight: reads (of them 0 bytes) | 79 (61) | 64 (52) | 76 (60) | 69 (56) |
| their 128 KiB chunks new / old / both / zeros | 145 / 4 / 0 / 158 | 111 / 8 / 0 / 113 | 94 / 4 / 0 / 137 | 85 / 0 / 0 / 129 |
| truncate in flight | 1 | 0 | 2 | 0 |
| rest | 2 | 0 | 0 | 2 |
| `OTHER` | 0 | 0 | 0 | 0 |

Per source, both checks together: `19bdc27db` 20 runs, 160 reads = 155 rewrite in flight (121 empty; chunks 239 / 8 / 0
/ 295) + 3 truncate in flight + 2 rest; `6ede10a1e` 20 runs, 135 reads = 133 rewrite in flight (108 empty; chunks
196 / 8 / 0 / 242) + 0 + 2 rest; `OTHER`, `BAD-HEALED`, `BAD-STAYS` 0 for both. No saved read was dropped at the cap.

- **The read that stopped it, and what the product did** (the first of the three truncate-in-flight cases, `19bdc27db`): client B read
  `w2/d002/f003952` and got version 0's length, **198,604 bytes, holding version 1: its 35,114 bytes, then zeros to the
  end** (compared whole). A's version 1 was a "shrink": `open`, `fstat`, one `ftruncate` to 35,114, `close`, from
  07:10:43.9503Z to .9563Z; B's read began .9518, 1.4 ms after A's `open` began, and had returned by .9572. So the length
  B used was the one from before the truncate and the tail it got was the one from after. B's re-read 2 s later and a
  fresh mount after both clients ended read version 1. B's client log has no line naming the inode (330411), so it does
  not tell whether the length came from a cached attribute, the `open` or a `getattr`, nor whether the zeros came from a
  trimmed chunk, a missing chunk read as a hole, or the kernel filling a short reply. The one related line is the hole
  count (`efs: read hole`, at most one a second): 208 at .730 and 210 at 07:10:44.912, so one hole in between was not
  printed; whose it was is not known. The first classifier said `OTHER` (the cut lies inside a 128 KiB chunk).
- **All seven reads outside the rewrite class** (client B, each with a "shrink" of version k in flight; every one has
  version k-1's length; bytes compared by [k17_shapes.py](../../../scripts/evidence/s6/k17_shapes.py)). Truncate in
  flight is version k, then zeros. "Rest" is version k-1 up to a 512 KiB or 1 MiB offset, past version k's length, then
  zeros: length and first part from before the truncate, tail from after. It is not the class and not `OTHER` (its chunks
  are old or zeros, with k's truncate in flight).

| run | file | class | read bytes | version k's length | old bytes up to | re-read |
| --- | --- | --- | ---: | ---: | ---: | --- |
| unchanged, new, 1 | `w3/d036/f003086` | rest | 1,241,678 | 161,597 | 1,048,576 | file gone |
| unchanged, new, 3 | `w2/d002/f003952` | truncate in flight | 198,604 | 35,114 | | version k |
| unchanged, new, 7 | `w0/d043/f003993` | rest | 560,610 | 248,815 | 524,288 | version 2 |
| fixed, new, 4 | `w2/d012/f003162` | truncate in flight | 1,749,085 | 289,976 | | version k |
| fixed, new, 5 | `w1/d044/f002094` | truncate in flight | 532,421 | 197,571 | | version k |
| fixed, old, 5 | `w2/d012/f003162` | rest | 1,749,085 | 289,976 | 524,288 | version k |
| fixed, old, 5 | `w0/d014/f003564` | rest | 648,295 | 174,010 | 524,288 | version 5 |

  Three of the four "rest" re-reads did not read version k (two a later version, one a deleted file). The other two
  truncate-in-flight windows, A's `open` start to `close` end and B's read start to save time: fixed, new, 4:
  08:21:26.1673Z to .1860Z and .1762 to .1890; fixed, new, 5: 08:26:36.2993Z to .3126Z and .3085 to .3141.
- **Inside the rewrite class** (a rewrite is `ftruncate` to 0, then writes), the 59 non-empty reads by length and by
  the order of their chunks' contents, new / old source: the **old length, all zeros** 2 / 3; the old length, old data
  then zeros 2 / 2; the new length with zeros before, between or after new data 30 / 18; 3 MiB, a length of neither
  version, new data and zeros 0 / 2. So a read with the length from before a truncate and zeros from after it occurred on
  both sources. These are accepted for the harness as in flight; whether the product may show them belongs to the same
  open contract question.
**Facts for the contract question** (open, with the user: may a read that races a truncate show the old length with
zeros?). All reads below are client B's, each has version k-1's length, with k's modification in flight (a `shrink` is
one `ftruncate`; a rewrite is `ftruncate` to 0, then writes). `new` is `19bdc27db`, `old` is `6ede10a1e`, 20 runs each.
Re-read: B's, about 2 s apart, until a version matched; final: a fresh mount after both clients ended. Source: the
`SHAPE` lines of `shapes.txt`.

| shape of the read | new | old | re-read: version k / later / file gone | final: version k / later / file gone |
| --- | ---: | ---: | --- | --- |
| truncate in flight: version k, then zeros | 3 | 0 | new 3 / 0 / 0 | new 1 / 0 / 2 |
| shrink in flight: old data to 512 KiB or 1 MiB, then zeros ("rest") | 2 | 2 | new 0 / 1 / 1; old 1 / 1 / 0 | new 0 / 1 / 1; old 0 / 0 / 2 |
| rewrite in flight: all zeros | 2 | 3 | new 1 / 0 / 1; old 3 / 0 / 0 | new 0 / 0 / 2; old 1 / 0 / 2 |
| rewrite in flight: old data to 512 KiB, then zeros | 2 | 2 | new 1 / 1 / 0; old 2 / 0 / 0 | new 0 / 1 / 1; old 0 / 1 / 1 |

No read of these shapes ended in content that matches no version. Not in the table: rewrite reads with the new length and
zeros before, between or after new data (30 / 18), two partial 3 MiB rewrite reads (old source), and empty reads.

**Coordinator's record (Nov 27):** K017's cell stands as PASS under the new criterion; the xorinox mismatch is recorded
as a race of the check, whose harness verified while the writer ran (since fixed), not reproduced under the earlier check
in 20 runs. The runs here did not show that race; the support is the replay (both files hold a version) and the harness's
missing order between A's last write and B's final reads.

- **Limits:** one host, TCP, 40 short runs. The window test uses A's `open` start to `close` end and B's read start to
  save time. Which layer supplied the old length is not known (above); no line of B's client log names any of the 16 inodes
  whose read had the old length and zeros (3 truncate in flight, 4 rest, 9 rewrite), so it does not say where those
  zeros came from either (`zeros.txt` `a949da96…` beside the copy).
- **Raw** (not in Git): the run directory, node9900 `/tmp/efs-s6-k17ab/`, was deleted Nov 27 from 10:16Z on the
  coordinator's line; the 40 runs' stores, the replay's stores, the node9900 copy of the xorinox stores and the build
  trees are not kept. The daemon logs of the runs and the replay (123), its two build logs, the replay's log and two read
  files and `k17_replay.py` are gzipped on the ORCD shared home, `~/efs-artifacts/s6-k017-campaign-20261127/`
  (`SHA256SUMS` `9bd6924d…`, verified; `ORIGINALS.sha256` `0689e4aa…`, each `.gz` read back against it; `PRUNED.txt`).
  Copied to the Mac 09:09:30Z to 09:09:37Z, read-only on the host, sums checked (1,494 files, compared equal with the
  host's again before the deletion): `/Users/mike/efs-artifacts/s6-k017-campaign-20261127/` with `files/` (`results.txt` `fe762a7e…`,
  `reclass.txt` `cbfcacf1…`, each run's saved reads, settled files, A's writes log and client logs; no stores, no daemon
  logs), `SHA256SUMS` `e45a46dc…`, and made from them `final.txt` `2e00662a…` (`reclass.txt` and `results.txt` from line
  87), `table.txt` `3fb5d82a…` (`k17_ab_report.py --table final.txt`) and `shapes.txt` `1aca8fe6…`
  (`k17_shapes.py files final.txt w125_concurrent.py`). The stopping read's sha256 `ea77345f…`. The xorinox stores' copy:
  `/Users/mike/efs-artifacts/s6-k017-mismatch-20261127/`, `SHA256SUMS` `7a424213…`.

## After the dry run on node9900: K017 rerun, then DC alone

Run once on Nov 27 by a one-time script, `after_dry_run.sh`, since deleted (third review): `git show
e84822659:scripts/evidence/s6/after_dry_run.sh` (sha256 `a4fb972e…`, the copy that ran). It ran, with nothing of this
session beside it, the K017 150 s smoke, one 3600 s K017 run, then group `DC` alone with that branch's `scripts/`
against the dry run's binaries, and copied `DC`'s output to `ARTIFACTS/dc-only` itself. The driver does this now:
`--groups Hg,DC --copy-to COPY` (the `DC` row above).

Checks of that run: `ARTIFACTS/after.rc` (`DC rc=0`), `hg-rerun/series.txt` (`VERDICT reclaim`), `hg-rerun/long.out`
(`VERDICT K17`), `dc-only/groups.tsv`. Output stays outside Git with `SHA256SUMS`. Afterwards delete
`/tmp/efs-s6-run/{hg-rerun,dc}` (done Nov 27, [what was kept](candidate-dry-run-20261126.md)) and the decoder build tree
under `~/efs-artifacts/decoder-check/` (not part of that cleanup).

## Per-member RDMA proof, live on soft RoCE (amd, Nov 27)

Purpose: the owed live check of the batch's `@members` proof (D63): a repetition passes only if every member and mount
shows `transport rdma: rdma on <dev>`. **PASS**: it accepted a repetition with all on rdma and refused a passing one
with one mount on tcp. **This is soft RoCE (`rxe0`), not an HCA: no RDMA qualification claim.** The soak (`SR`) and cell
(`Q*R`) proofs were not exercised.

- **Source:** `46d23904f` (devel `5360d98ee` merged; `src/`, `include/`, `Makefile` equal to devel), plus
  `scripts/evidence/s6/rdma_proof_k33.py` (sha256 `51b848dc…`), committed after the run; `candidate_run.py` `d78b0946…`.
  Built by `make -j32 all EFS_GIT_ID=46d23904f`, then `make test`, which stopped at a test failure (below) after the
  daemons were built: `tests/faults/efsd` `7024c53c…`, `efs-fuse` `cb4ed7a8…`, `efs-mgmt` `efffe996…`.
- **Environment:** `amd` (32 cores, Ubuntu, gcc 15.2.0, Python 3.14.4), `rxe0` over the Wi-Fi device `wlp194s0`, one
  host, loopback addresses, `tests/test_k33_payload.py` (five members, two joining; four mounts over the run; 1 GiB
  quota each, direct I/O), ports 18600 to 18699, `TMPDIR` under `$HOME`.
- **Commands:** from the tree, with `P` a directory holding one command file per repetition, each one line
  `NAME<TAB>1<TAB>COMMAND`, where COMMAND is `python3 scripts/evidence/s6/rdma_proof_k33.py` for `all-rdma`, with
  `FORCE_TCP_NODE=3` before it for `one-tcp` and `FORCE_TCP_MOUNT=mnt-b` for `mount-tcp`:

```bash
for n in all-rdma one-tcp mount-tcp; do RDMA_DEV=rxe0 RDMA_IP=10.0.0.206 scripts/evidence/x6/run_cmds.sh $PWD $PWD $P/or $n rdma $P/$n.cmds; done
```

```bash
PYTHONDONTWRITEBYTECODE=1 P=$P python3 -c "import os,sys; sys.path.insert(0,'scripts'); import candidate_run as c; from pathlib import Path; P=Path(os.environ['P']); print(c.rep_checks(P,'OR','rxe0')); print(c.rep_checks(P,'OR')); print({n: c.rep_unshown((P/f'or/{n}/{n}-1.log').read_text(),'rxe0') for n in ('all-rdma','one-tcp','mount-tcp')})"
```

| repetition | run | with the `rxe0` proof | without a device check |
| --- | --- | --- | --- |
| `all-rdma` | rc 0, 22 s | **PASS**; 5 members and 4 mounts on rdma | PASS |
| `mount-tcp` (mount `mnt-b` on tcp) | rc 0, 22 s | **NOTRUN**: `transport not shown by rep 1: 'efs-fuse: transport tcp (EFS_TRANSPORT=tcp)'` | PASS |
| `one-tcp` (member 3 on tcp) | rc 1, 35 s | **FAIL** (`rc 1`) | FAIL |

`one-tcp`: the cluster never forms; the logs of members 1 and 2 shown with the failure repeat `segmented RDMA setup
failed or incompatible peer`, so a member forced to tcp is refused by the product before the proof matters. The proof
alone also refuses that log, naming `n4.log has no transport line` (member 4 never started; it reports a missing line
before a tcp line). Afterwards no `efsd`, `efs-fuse` or FUSE mount was left. The proof reads each process's transport start line only: the
member logs went with each repetition's `TMPDIR`, so no line showing an RDMA connection or traffic was kept. An earlier pass of the first two
repetitions, with the script before `FORCE_TCP_MOUNT`, gave the same two results.

- **Raw** (not in Git): amd `~/efs-s6/proof2/` (`SHA256SUMS` `4d7c0b95…`), copied with the earlier pass and the test logs
  to the Mac, `/Users/mike/efs-artifacts/s6-amd-20261127/` (`amd-raw.tar.gz` `2d75fe7b…`).

**Repeated at `5a206397a`** (10:59Z to 11:00Z, a fresh tree built by `make test`; `tests/faults/efsd` `456a594b…`,
`efs-fuse` `9dc7313d…`, `efs-mgmt` `143ca7a0…`): the same three verdicts and reasons (22, 21 and 35 s); raw amd
`~/efs-s6/proof3/` (`SHA256SUMS` `b7a3cca4…`), Mac `amd-raw-5a206397a.tar.gz` `053d9c50…`.

**`make test` on amd at `5a206397a`: FAIL, one of 696 command lines** (583 `python3`, 113 `tests/` binaries; five
shell blocks beside them passed; `make -j32 all`, then `make -i test`, 10:58Z end, log `b7d57f68…`). One NOTRUN
(`test_cluster_stop.py`: no cluster scripts), and `test_qualify_rdma_live` skips its hardware part. The first run, at
`46d23904f`, FAILed three: `test_candidate_run.py` (Ubuntu's multi-call `sleep` refuses to run under the name `efsd`;
fixed in `5a5783e18`), `test_k161_retained_create_parent.py` (gcc 15.2 keeps a call in a branch the harness does not
run, `efs_kv_lane_shard` unstubbed; stubbed in `5a206397a`), and the one that remains, `test_txn_stack_frames.py`.

That test stops at the first source over a limit. Measured with its own functions over all six sources (log
`6bfc8a41…`; gcc `(Ubuntu 15.2.0-16ubuntu1) 15.2.0`, flags `-O3 -g -fno-omit-frame-pointer -march=native
-mtune=native -std=c99 -Wall -Wextra -D_GNU_SOURCE -Wno-stringop-truncation -Wno-format-truncation`, the four
`EFS_*` build-identity defines, `-Iinclude -Isrc/common -Ideps/blake3`, plus `-fstack-usage` and the source's
directory), **five** functions are over; every other function is within its limit and both mutants are refused. Limits
and code are unchanged (a row is the coordinator's):

| function | source | gcc 15.2 bytes | limit | gcc 11 measured (table) |
| --- | --- | ---: | ---: | ---: |
| `server_raft_host_rename_at` | `raft_host.c` | 125,240 | 123,904 | 122,496 |
| `host_report_once` | `raft_host.c` | 31,704 | 26,624 | 25,208 |
| `server_raft_host_mkdir` | `raft_host.c` | 29,000 | 25,600 | 23,664 |
| `host_put_orphan_pass` | `raft_host.c` | 8,208 | 8,192 (default) | not listed |
| `cmd_status` | `efs_mgmt.c` | 76,448 | 73,728 | 72,256 |

```bash
make -j32 all && make -i test
```

The all-sources measurement runs the test file up to its first `with` block and calls its `frames` and `over` for each
source and mutant without asserting ([`frames_all.py`](../../../scripts/evidence/s6/frames_all.py), also in the Mac
directory).

## K106 halt fsync on the fix, 30 runs (amd, Nov 27)

Purpose: the 30-run series on [K106](../k/K106.md)'s fix that had not been run on amd. **PASS, 30 of 30**: with one of three
members frozen for 20 s, none of 886,140 calls (221,535 each of `open(O_CREAT|O_EXCL)`, `write()`, `fsync()`, `close()`)
returned an error. No `stage=put-window`, `report-slot-timeout` or `report-sync-fail` line in any client log. The longest
call of a run was 6.06 to 6.47 s (`fsync` or `open`); each client log has one `node-waiter-cut` line. This does not
close K106: the row's open case (a member halting 3.5 s into a synchronous REPORT) is not what this test does.

- **Baseline:** K106's row: 5 of 30 runs failed with `EIO` on devel `6ede10a1e` on node9900. Another host; no unfixed
  control ran on amd.
- **Source and build:** devel `e712d5127` (`git archive`, source unchanged), `make -j32 efs-mgmt efs-fuse
  tests/faults/efsd EFS_GIT_ID=e712d5127`: `efsd` `e5b95122…`, `efs-fuse` `e5ba977d…`, `efs-mgmt` `a853cc01…`;
  test `5f4bf6cc…`.
- **Environment:** `amd` (32 cores, kernel 7.0.0-43, Python 3.14.4, ext4), three loopback members and one mount, both
  Raft groups led by node 3, TCP, buffered I/O, `K106_QUOTA=16G`, 4 threads, 256 KiB files; `SIGSTOP` at 5 s, `SIGCONT`
  at 25 s, end at 30 s. Ports 18600 to 18606 through [`ports_18600.py`](../../../scripts/evidence/s6/ports_18600.py)
  (test file unchanged; no Python 3.14 workaround needed). 16:45:48Z to 17:03:31Z, no other `efsd` or screen at start.
- **Command**, from the built tree in `screen`, `TMPDIR` under `$HOME`, `C` a file of one line (TAB separated) `k106`,
  `30`, COMMAND:

```bash
scripts/evidence/x6/run_cmds.sh $PWD $PWD $OUT k106 tcp $C
```

  COMMAND: `K106_QUOTA=16G K106_KEEP=1 python3 scripts/evidence/s6/ports_18600.py tests/test_k106_halt_fsync_live.py;
  rc=$?; mkdir -p $KEEP && for w in $T/efs-k106-*; do cp $w/ops.jsonl $w/c/mnt.log $w/c/n[123].log $KEEP/; done; exit $rc`.
  Cleanup: the runner deletes each run's `TMPDIR`; the tree was deleted afterwards.
- **Raw** (not in Git): Mac `/Users/mike/efs-artifacts/k106-fix30-20261127/` (`SUMMARY.txt` with the per-run table,
  run and client and member logs, `ops.jsonl`; `SHA256SUMS` `6b5f0508…`).

**amd tree removed:** `~/efs-s6` was deleted from amd at 17:05Z on Nov 27. The `~/efs-s6/proof2/` and `proof3/` paths
above are gone; their files are in the Mac directory named with them (the remaining `.sh`, `.rc` and `.head` files:
`amd-raw-rest.tar.gz` `9907d3f2…`).

## Not verified

No group ran. The commands' flags were read in the scripts' argument parsers, not run (`--work`, `--rel`, `--root`, `--port`). The `Q` row-to-gate mapping (`gates` column) is taken from the plan page's row text. Remaining gate: phase 2.
