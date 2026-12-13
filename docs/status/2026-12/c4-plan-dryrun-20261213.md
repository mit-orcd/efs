# Candidate 4 plan dry run: cut-day run sheet (Dec 13)

A read-only check of `scripts/candidate_plan.tsv` and `candidate_groups.tsv` against the K rows that block alpha and are VERIFY or FIXED, and against the [run book](candidate-4-runbook-20261213.md). Read on devel `8a30e1bd6`; decision D122. No host was used. `python3 tests/test_candidate_run.py --check-plan`: **PASS** (on the Mac). Verdicts for the rows themselves: NOTRUN.

**Result.** 26 rows (17 VERIFY, 9 FIXED), each with one plan line. Every group they name exists, and every recipe test is in the tree and in a recorded `make test-all` command. Lane walls match the run book. `Hh` (K018) is in no lane. The one trap for cut day is how lanes are started (below).

## Order of the day

1. K rows land, one head is frozen; on each fcstor host check `quota -s`, then build both trees (run book, "Paths" and "Dry checks"). Build time is not measured.
2. RDMA rows on the cut head, outside the plan: K018 (fcstor012, 013, 005, client 006, 45 min) beside K015 then K033 (fcstor003-004, about 1 h); then K021 (fcstor011-013 and mounts on 003-006, 40 min), which waits for K018 and also for K015 and K033 to free 003-004. At least 1 h 40 min plus K033.
3. Lanes A-E in parallel: about 4.9 h (lane B).
4. `candidate_run.py --combine` over all attempt directories; K183 and K198 memory dispositions by hand (D68).

Total at least **6.6 h** plus builds.

## Starting a lane

`--groups X` selects the **rows** that name X and then runs **all** of their groups: a bare `--groups SR,K106` also runs `OT`, `SK` and `OR`. One invocation takes one `--transport` and silently skips the other transport's groups. So each lane needs the `--skip` form of the [instructions page](../2026-11/candidate-run-instructions-20261130.md), one attempt per transport, each with its own empty `DIR`, and `--dry` read first:

```bash
G='SR'; SKIP=$(awk -F'\t' -v g="$G" 'BEGIN{split(g,a,",");for(i in a)w[a[i]]=1} !/^#/ && NF>1 && $1!="group" && !($1 in w){printf "%s%s",s,$1; s=","}' scripts/candidate_groups.tsv)
```

then `--dry --groups "$G" --skip "$SKIP"`; only the lane's groups may show `run`. (The one-liner was run once on the Mac for `SANA,Hi`; the `--dry` step was not run.) A host's two attempts run one after the other, RDMA first. RDMA attempts on fcstor take `--rdma-dev mlx5_2`. The driver runs groups in the groups-file order, not the run book's lane order; the order below is the driver's.

| lane | host | attempt: groups in driver order | wall |
| --- | --- | --- | ---: |
| A | fcstor003 | rdma: `SR`; tcp: `K106` | 15,621 s |
| B | fcstor004 | rdma: `SIR`; tcp: `Q6T Q3T Q9T` | 17,687 s |
| C | fcstor005 | rdma: `Q6R Q3R Q9R OR`; tcp: `SANA Hi` | 15,727 s |
| D | fcstor006 | tcp: `E3 SANT K111 SK` | 16,441 s |
| E | amd | tcp: `Ha Hb Hc He K252 K272 K273 K280 K283 K268 K284 K289 K293 K255 K291 K296 IN K298 K297 K330 K236 Hd K125 PN RH SC RN G ML LF Hg OT SIT` | 16,596 s |

## Rows, groups, lanes

"Done" is when the last lane the row needs has run.

| rows | plan groups | lanes |
| --- | --- | --- |
| K015, K029 | `OT`, `OR`, `SK`, `SR` | E, C, D, A |
| K033, K044 | `Q3T Q6T Q9T`, `Q3R Q6R Q9R`, `Hd` | B, C, E |
| K038 | `G`, `SC`, `Hi` | E, C |
| K183, K198 | `SK` | D |
| K300 | `OR` | C |
| K021 | `Hc` | E |
| K208, K256, K282, K301, K329, K335, K338, K341, K367 | `G` (recipe tests) | E |
| K236, K255, K283, K293, K297, K298 | `G` and the row's own group | E |
| K344 | `G`, `OT` (`sigkill-8k`), `IN` | E |
| K018 | `Hh` | **none** |

Lanes C and A-D are fcstor (`mlx5_2`), so every RDMA group has RDMA. All of lane E is TCP. No blocking VERIFY or FIXED row needs `DC`, the other group no free host can run.

## Flags

### 1 and 2. Plan lines, tests, lanes

| flag | finding |
| --- | --- |
| rows with no plan line | none |
| missing tests or scripts | none (check-plan) |
| group in no lane | `Hh` (K018): the run book lists it under "Groups no free host can run" |
| RDMA group in a lane without RDMA | none |
| run book gap | its Groups table has no `IN` row, so `IN` has no wall there (ceiling 600 s; the groups file says about 20 s a run, 3 runs) |
| open blocking rows with no line yet | K342, K347, K349, K369, K374 (OPEN). Each needs a line when it turns FIXED or VERIFY; `docs-check` fails without one |

### 3. Lines that need ior (D122)

| row | group | on cut day |
| --- | --- | --- |
| K018 | `Hh` | NOTRUN (needs 36 ranks on one host and is deferred); the row's Owed line closes it on the concurrent run instead |
| K038 | `Hi` | runs on fcstor005 with the existing ior 4.0.0 (D119) |

No other plan line names `Hh` or `Hi`.

### 4. Owed items candidate 4 does not run

A candidate PASS does not close these by itself.

| row | Owed names | where it runs |
| --- | --- | --- |
| K015 | lost-reply mode on distinct hosts, cold-remount read | RDMA rows step (the historical A/B is NOTRUN, D116) |
| K018 | one concurrent run on the cut head | RDMA rows step |
| K021 | the W119 RDMA, query and blocked-stop gates, and W65 beyond TCP; plan `Hc` is TCP | seven mounts: RDMA rows step, whose line does not name query or stop checks; `OR`'s `k21-seven-clients` has both, on one host (fix 1) |
| K033 | one H10 run over RDMA | RDMA rows step |
| K029 | Owed line says "RDMA append qualification and sustained load (S1)"; the newer ruling (wave 575) closes it on candidate 4's `SR` | candidate (Owed line is stale) |
| K038 | the user's acceptance after `G`, `SC`, `Hi` | user |
| K183, K198 | after alpha: 12 h (K183: 20 h if noisy) unstopped runs; the 4 h soak reads the trend NOTRUN | after alpha (D68) |
| K256 | RDMA figures on otherwise idle hosts, the rejected-probe cell, a cause for the rebuild PUT failures | **no run planned** |
| K255 | a natural stall on a disk-backed run; a failed admit or timed-out segment write still pauses 30 s | **no run planned** |
| K283 | leader change during the batch, restart before RETIRE, live recovery re-drive, RDMA, 6-9 members (and sanitizers) | **not covered**, beyond what `SANA`/`SANT` include |
| K293 | `rmdir` of a just-renamed directory, cross-directory and aborted renames | **no run planned** |
| K298 | RDMA, more than three members, `chmod`/`utimensat`/`fallocate`/`stat` across a stop on a mount | **no run planned** |
| K282 | a recurrence of `ftruncate()` EBUSY in candidate 4 reopens it (wave 399) | read `G` for it |
| K300 | a host-capacity statement for the user: intel1 over TCP stays marginal | user |
| K329 | its own cell, own load, 20 runs on amd with K369; the plan runs only the five unit tests | **separate run** (K342 rerun head) |
| K341 | decided by the K342 rerun (no admitted-read timeouts, no pump pass over 400 ms) | **separate run** |
| K367 | the K342 session's natural-election series on the fixed head | **separate run** |
| K335 | `ftruncate()` beside a live and a dead appender, mounted; the line also says mounted runs passed Dec 11 | unclear: restate the Owed line |

## 5. Walls

The plan has no repetition counts: a group runs once, and its own repetitions are inside its wall. Sum of the run book's per-group walls:

| lane | groups | sum | run book | groups-file `wall_min` sum |
| --- | ---: | ---: | ---: | ---: |
| A | 2 | 15,621 s | 15,621 s | 289 min |
| B | 4 | 17,687 s | 17,687 s | 666 min |
| C | 6 | 15,727 s | 15,727 s | 282 min |
| D | 4 | 16,441 s | 16,441 s | 297 min |
| E | 33 | 16,596 s (without `IN`) | 16,596 s | 419 min |
| all | 49 | 82,072 s | 82,072 s | |

`wall_min` is an upper guess for ordering (`SIR` 480 min and `SIT` 189 min dominate B and E), not a second estimate. `SIR` took 6,966 s and 14,049 s in the last two candidates.

## Proposed fixes for the coordinator

Two optional changes to the plan, the rest to text.

| # | row or file | current | proposed | why |
| --- | --- | --- | --- | --- |
| 1 | K021, `candidate_plan.tsv` | `K021 a Hc - - - tcp 3 2` | `K021 a Hc,OR - - OR=k21-seven-clients either 3 86` | `OR` already runs `seven_clients.py` over RDMA (query load, seven clean stops), so it costs no time and the row is then judged on RDMA too. One host: not the seven-mount multi-host run |
| 2 | K018, `candidate_plan.tsv` | `K018 a Hh - - - tcp 3 2` | `K018 c - - - - tcp 0 0` (as K343) | `Hh` cannot run (D122) and the row closes on the concurrent run; both forms read NOTRUN, this one stops an unskipped attempt from starting `Hh` |
| 3 | run book, "Lanes" | does not say how a lane is started | one attempt per lane and transport with `--skip`, as above | otherwise a lane runs other lanes' groups and skips its other transport |
| 3b | run book, "Groups" | no `IN` row | add `IN`, tcp, 3, amd (E), ceiling 600 s | lane E runs it; its wall is missing from the sum |
| 4 | K029 Owed (K row) | "RDMA append qualification and sustained load (S1)" | "Closes on candidate 4's `SR` soak (D63)" | matches the Dec 13 ruling |
| 5 | K335 Owed (K row) | asks for a mounted run and says one passed | name what is still open, or "the candidate run" | cannot be read as done or owed |

The table shows fields separated by spaces; the file uses tabs.

## Owed parts of K255, K256, K283, K293, K298 (second pass, devel `a1abfe470`)

Paper only, nothing run. Outcomes: **a** an existing group covers it, **b** a separate run (commands in the [run book](candidate-4-runbook-20261213.md), "Runs outside the lanes"), **c** not needed for alpha 1.0. All five rows block alpha, so every **c** goes to fable. Each "row says" is from line 13 of `docs/status/k/K<n>.md`.

| row | row says | outcome | reason |
| --- | --- | --- | --- |
| K255 | "Candidate group K255 on a frozen candidate (candidate 4)" | a: `K255` | already planned |
| K255 | "a natural stall on a disk-backed run (quota never reached)" | b | the two Dec 10 runs never filled a member (137 MiB of 1 GiB) on a busy amd disk; fcstor NVMe is idle |
| K255 | "a failed admit or timed-out segment write still pauses 30 s" | **c, fable** | needs a member at its quota and a failed admit or a timeout; no case produces it ([page](k255-packer-full-pause-20261210.md):117; `src/server/packer.c:995-1137`). It can still end `close()` with `ENOSPC` while packing could free room. Holds only if the stall run does not name `admit_errors` |
| K256 | "The candidate run" | a: `G` (`test_raft`) | already planned |
| K256 | "RDMA figures without other runs on the hosts" | b | the Dec 11 RDMA series shared node9900/9901 with another agent |
| K256 | "the rejected-probe cell" | **c, fable** | a unit cell for one line of `on_ae_rep()` that no test can observe otherwise ([page](k256-leader-cost-20261211.md):75, :348); no program-visible part |
| K256 | "a cause for the rebuild PUT failures in fix run 5" | **c, fable** | an investigation, not a run: rebuild PUTs over their 800 ms bound under load; no errno reached a program. Give it its own non-blocking row (search the register first) |
| K283 | "sanitizers" | b | `test_fin_abort_handoff` is not in `sanitizer_check.sh`, so `SANA`/`SANT` do not run it ([page](k283-resolve-batch-20261211.md):89) |
| K283 | "a leader change during the batch, a restart before RETIRE, live recovery re-drive" | **c, fable** | page: the real leader-change path "was not produced" (:56) and recovery's call is "covered by reading only" (:88). Anything but all-OK falls back to the pre-fix loop, covered by harness cases; **a recovery re-drive whose batch succeeds is new code, seen only in the harness** |
| K283 | "RDMA and 6-9 members" | **c, fable** | by reading, the change batches commands inside the member and depends on neither |
| K293 | "rmdir of a just-renamed directory" | **c, fable** | by reading, `server_raft_host_rmdir` (`src/server/raft_host.c:25977`) looks the name up with `host_txn_coord`, so a decided rename's new name is found (not `ENOENT`, as `unlink()` had it) and removal is a transaction that meets the intent. Not run |
| K293 | "cross-directory and aborted renames" | **c, fable** | by reading, the fix tests for an intent on the name `unlink()` is given, whatever directory it came from (`src/meta/meta_apply/namespace.c:122`, `:220`; [page](k293-fix-20261210.md):61); after an aborted rename `ENOENT` is the right answer |
| K298 | "Candidate group K298 on candidate 4" | a: `K298` | already planned |
| K298 | "RDMA, more than three members" | a: `SK`, `SR` | 7 members, TCP and RDMA, with member stops and `ftruncate()` in the load; the row's wave 402 pointer says candidate 4's soak verifies the fix. Plan line below ([page](k298-barrier-cancel-ebusy-20261211.md):99) |
| K298 | "chmod/utimensat/fallocate/stat across a stop" | a for the cancel path: `G` (`test_k171_progress` runs `delegation_lifetime.py`); **c, fable** for a mounted run | all go through `efs_metadata_end()`, where the fix is |

### Changes for the coordinator to apply

Plan, one line (tab separated in the file); apply it only with a yes to the soaks judging K298, since any `SK` or `SR` failure then fails the row:

| row | current | proposed |
| --- | --- | --- |
| K298 | `K298 a G,K298 test_k171_progress - - tcp 3 30` | `K298 a G,K298,SK,SR test_k171_progress - - either 7 270` |

Owed lines, after fable rules on the **c** parts:

| row | proposed `- Owed:` |
| --- | --- |
| K255 | Candidate group K255 and the disk-backed stall run (runs outside the lanes). Stated limit, not owed: at a full quota a failed admit or a timed-out segment write still pauses that group 30 s. |
| K256 | The candidate run; the RDMA create-rate series and no other load (runs outside the lanes). The rebuild PUT failures are row K<new>. |
| K283 | Candidate 4; the sanitizer run of `test_fin_abort_handoff` (runs outside the lanes). Not owed for alpha 1.0: live leader change, restart before RETIRE, recovery re-drive, RDMA, 6-9 members. |
| K293 | Candidate group K293 on candidate 4. Not owed for alpha 1.0: `rmdir()`, cross-directory and aborted renames. |
| K298 | Candidate groups K298, SK and SR on candidate 4. Not owed for alpha 1.0: a mounted `chmod`/`utimensat`/`fallocate`/`stat` across a stop. |

### Code needed before the cut

Each to be smoked once on devel: `--transport`/`--rdma-dev` in `h10_distinct_hosts.py` (K033); the mount directory (and, if D117 applies, a mount host) in `k256/three_hosts.sh` (K256). The other commands need none.

### Run book inconsistencies found

- "RDMA rows" still says K018, K015 and K033 run in parallel, with K015 on fcstor003-004 only. "Runs outside the lanes" gives K015 members 012, 013, 005, which are K018's: they cannot run together. Commands follow the newer table.
- Serial, those four steps are about 2 h 35 min (45 + 60 + 10 + 40), not 1 h 40 min; with lane B the day is about 7 h 30 min plus builds and the runs after the lanes.
- H10 needs five hosts, not "the K015 hosts".
