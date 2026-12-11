# Candidate 3, TCP half: frozen commit `2e855776f` (Dec 10)

**Verdict: FAIL.** 221 plan rows: **PASS 181, FAIL 9, NOTRUN 31**. One failure is new and in the product (soak SK: `ftruncate()` returned -1 `EBUSY`, 5 rows). The other 4 failed rows come from a test or a host, and each failed check passed in another attempt. 28 of the NOTRUN rows wait only for the RDMA half.

- **Purpose and gate:** the TCP groups of the [candidate run plan](../2026-11/candidate-run-plan-20261124.md) on candidate 3, the acceptance run of the FIXED and VERIFY rows. No K row or ledger row is changed here. Baseline: [candidate 2](candidate-2-d1b39f19b-20261207.md).
- **Source and binaries:** `2e855776f0988995a1632c77a146cb250e3d9fcc`, `git archive` trees, built on each host as `SRC` and `FAULTS` with `EFS_GIT_ID=<40 digits> EFS_GIT_DESCRIBE=2e855776f-cand`. libfuse 3.18.3 (commit `3dbcfce6`): on ORCD a copy of the prefix the RDMA session built after the user's yes, on amd a copy of an existing prefix. ORCD: gcc 11.5.0, Python 3.9.25. amd: Ubuntu 26.04, Python 3.14.
- **Environment:** every group is a private cluster on one host, TCP over loopback, `O_DIRECT` fragment I/O, quotas as each script sets them. Stores on `/data1/efs/runs/cand3tcp` (node9900, node9901, amd) or `/data1/08/cand3tcp` (fcstor).

## Failed rows

| Rows | Check | Kind | What happened |
| --- | --- | --- | --- |
| K015, K029, K043, K183, K198 | SK (fcstor004) | **new** | `ftruncate()` returned -1 `EBUSY` while the metadata leader was being stopped cleanly. See below. |
| K021 | Hc (amd) | host load | all 7 POSIX suites failed, mostly cases over their 30 s limit, while other sessions loaded amd. PASS on node9901 in 57 s against 441 s. |
| K033, K044 | Q6T `a13-node-addition` (node9900) | test | `scripts/qualify.py` refuses a layout under `/data1/efs`, which is where the store rule puts a node9900 run; the gate tested nothing. PASS on fcstor005 and fcstor006. Not fixed on devel `4f01832b9`. |
| K042 | Q6T `e2-client-stop` (fcstor006) | host | `fuser -m` hung in the kernel (`autofs_expire_wait`) and listed no holder. PASS on node9900 and fcstor005. |

Unit suite G (node9900): 1,089 commands, 2 failed, no row of their own; 4 NOTRUN for host limits, 5 over budget. Both failures are test code, reproduce on a Mac at the frozen commit, and have no fix on devel `4f01832b9`:

- `tests/test_k33_setup.py`: its stub process is `None` and `k33_daemons.start()` now reads `.pid` from it (`guard('pid', ...)`).
- `tests/test_tmpdir_hygiene.py`: `tests/test_store_durability.c` calls `mkdtemp()` directly.

## The `ftruncate()` failure

- **In POSIX terms:** a process on the second mount overwrites a file and calls `ftruncate(fd, 8192)`. The call returns -1 `EBUSY` within 0.9 s. POSIX does not list `EBUSY` for `ftruncate()`; a local file system returns 0. The soak stopped there, so the file's size and bytes afterwards were not read.
- **Condition:** 7-member soak, 5 members active, one host otherwise idle. At 22:11:31.06Z member 1, leader of metadata group 0, got a clean stop and stepped down voluntarily; member 2 led from 22:11:31.60Z. It was the 4th of 33 scheduled events (2,470 s in).
- **Trace (not a cause):** member 2 logged `report-busy ino=577537 phase=finish fail_rc=-13` at 31.464Z (-13 is BUSY). The failed process had exited by 31.88Z, so a second such line at 31.914Z came after it. Whether that inode is the file of the failed call was not checked. The client logged nothing.
- **Against the baseline:** candidate 2's SK ran the same seed (12345) and schedule, this event included, and passed 33 of 33.
- **Nearest rows:** [K204](../k/K204.md) is the same symptom (`ftruncate()` `EBUSY` across a leader change). Its row reads PASS here: its plan line is four unit tests in G, so they do not cover this case. [K282](../k/K282.md) (still OPEN) is `EBUSY` after 8 s, so it is not this wait. Its partial fix `53d0a6b4c` and [K280](../k/K280.md)'s `64e0e8faf` are the truncate-path changes since candidate 2. Devel has changed the truncate sweep again since the freeze (`4787407fc`); neither was tested against this failure. None of the upload and read changes under the other OPEN rows (K257, K260, K263, K264, K267, K269, K270) is shown to be involved.
- **Kept for this open investigation:** ORCD `~/orcd/scratch/efs/cand3-tcp-2e855776f/sk-evidence/o` (result, timeline, member and mount logs). SHA-256: `timeline.jsonl` `9b7e74f684bbe7f2fea6ff89616e610a16646f352ca858bd83dd4cf1286970c0`, `result.json` `759ad170c00c010f78fdd25526c8840f8729825d0e8752d91f1e79a05572e88b`.

## Other rows

| Rows | Verdict | Why |
| --- | --- | --- |
| K005, K006, K014, K031, K035, K036, K037, K039, K041, K048, K050, K112, K146 | NOTRUN | every TCP check PASS; waits for OR only |
| K034 | NOTRUN | every TCP check PASS; waits for OR, Q3R, Q6R, Q9R |
| K002, K004, K011, K016, K020, K147, K169, K173, K178, K197 | NOTRUN | every TCP check PASS; waits for Q3R, Q6R, Q9R |
| K022, K108, K109, K113 | NOTRUN | every TCP check PASS; waits for SIR |
| K018, K038 | NOTRUN | groups Hh and Hi need `ior`, not installed (the user decides) |
| K092 | NOTRUN | no command in the plan asserts the row |

PASS (181): K001, K012, K013, K017, K019, K028, K040, K045, K046, K047, K049, K054, K055, K061, K062, K063, K064, K066, K069, K070, K072, K074, K075, K079, K080, K081, K082, K083, K084, K085, K086, K087, K088, K089, K090, K091, K093, K094, K095, K096, K097, K098, K099, K100, K101, K102, K103, K104, K105, K106, K107, K110, K111, K114, K115, K116, K117, K118, K119, K120, K121, K122, K123, K124, K125, K126, K127, K128, K130, K131, K132, K133, K134, K135, K136, K137, K138, K139, K140, K142, K143, K144, K145, K148, K149, K150, K152, K153, K154, K155, K156, K157, K159, K160, K161, K162, K163, K164, K165, K166, K167, K168, K170, K171, K172, K174, K175, K176, K177, K179, K180, K181, K182, K184, K185, K187, K188, K189, K190, K191, K192, K193, K194, K195, K196, K199, K201, K202, K203, K204, K205, K206, K207, K209, K210, K211, K212, K216, K217, K218, K219, K220, K221, K223, K224, K225, K226, K227, K228, K229, K230, K231, K232, K233, K234, K235, K237, K240, K241, K242, K243, K245, K246, K247, K248, K249, K250, K251, K252, K253, K262, K272, K273, K274, K280, K284, K285, K286, K287, K288, K289.

## Groups by host

| Host | Groups (wall seconds) | Verdict |
| --- | --- | --- |
| amd | Ha 11, Hb 11, Hc 452, He 14, K252 31, K272 67 | Hc FAIL, rest PASS; stopped during K273 and ignored for K273 only |
| node9901 | Hc 62, K273 7, K280 4, K284 9, K289 8, Hd 66, PN 188, RH 89, RN 17 | PASS |
| node9900 | K125 84, SC 150, E3 456, SANA 815, SANT 1018, G 1116, Q6T 3147 | G, Q6T FAIL, rest PASS |
| node9900 | DC 7237 | PASS |
| fcstor003 | SIT 8352 | PASS |
| fcstor004 | SK 2473 | FAIL |
| fcstor005 | OT 2042, Q3T 4577, Q9T 2997 | PASS |
| fcstor005 | Q6T 3099 | PASS, the whole cell |
| fcstor006 | K111 367, ML 43, K106 1007, LF 24 | PASS |
| fcstor006 | Q6T 3243 | FAIL (e2 only) |
| fcstor011 | Hg 3651 | PASS |

**node9901 DC attempt, left out of the combine.** All 26 fuzz targets ran their time and then aborted in LeakSanitizer (`does not work under ptrace`): node9901 has `kernel.yama.ptrace_scope=2`. Control: an empty C program built with `-fsanitize=address` exits 1 there and 0 on node9900 (`ptrace_scope=0`). The node9900 run is the DC verdict. The other node9901 groups use no sanitizer or ptrace path.

## Throughput against candidate 2

Candidate 2 kept no per-gate performance figures, so only group wall times can be compared. Most groups run for a fixed time or a fixed round count, so this catches only large changes. No slowdown is visible among the runs on the same kind of host.

| Group | Candidate 2 (s) | Candidate 3 (s) | Host, 2 then 3 |
| --- | ---: | ---: | --- |
| Q6T | 3180 | 3147 | node9900, node9900 |
| Q3T | 4445 | 4577 | fcstor009, fcstor005 |
| Q9T | 3005 | 2997 | fcstor009, fcstor005 |
| OT | 2277 | 2042 | fcstor009, fcstor005 |
| SIT | 13238 | 8352 | fcstor012, fcstor003 |
| G | 1139 | 1116 | node9900, node9900 |
| E3 | 468 | 456 | node9900, node9900 |
| SANA / SANT | 802 / 981 | 815 / 1018 | node9900, node9900 |
| K125 | 138 | 84 | node9900, node9900 |

Different hosts, so not comparable; listed only to show that nothing hit a ceiling this time:

| Group | Candidate 2 (s) | Candidate 3 (s) | Host, 2 then 3 |
| --- | ---: | ---: | --- |
| Hg | 3769 | 3651 | node9900, fcstor011 |
| K106 (30 runs) | 1111 | 1007 | node9900, fcstor006 |
| PN / Hd | 185 / 65 | 188 / 66 | node9900, node9901 |
| K111 | cut at 7200 | 367 | node9900, fcstor006 |
| SC (10 passes) | cut at 200 after 7 | 150 | fstor007, node9900 |

Foreground figures of gate `d4-progress` (600 s load, 16 threads), recorded as a baseline for the next candidate:

| Cell, host | foreground ops | write+fsync 1 MiB p50 / max (s) | read 1 MiB p50 / max (s) |
| --- | ---: | --- | --- |
| Q6T, node9900 | 7827 | 0.042 / 0.178 | 0.036 / 0.082 |
| Q6T, fcstor005 | 5433 | 0.149 / 0.282 | 0.092 / 0.243 |
| Q3T, fcstor005 | 4731 | 0.257 / 0.457 | 0.117 / 0.203 |
| Q9T, fcstor005 | 2837 | 0.271 / 0.446 | 0.163 / 0.401 |

## Repeat it

Per host, from a `git archive` of the frozen commit extracted twice (`src`, `faults`), with a libfuse 3.18 prefix at `deps/libfuse` in each:

```sh
export EFS_GIT_ID=2e855776f0988995a1632c77a146cb250e3d9fcc EFS_GIT_DESCRIBE=2e855776f-cand EFS_GIT_BRANCH=candidate/2e855776f
make -j16 all efsd efs-fuse efs-mgmt                      # in src
make -j16 EFS_FAULTS=1 all efsd efs-fuse efs-mgmt         # in faults
make -j16 tests/faults/efsd tests/faults/symlink-client tests/faults/symlink-replay-client tests/faults/flock-client tests/faults/mapttl-client tests/faults/fullwait-client   # both trees; add EFS_FAULTS=1 in faults
```

Then, in `screen`, with `EFS_STORE_ROOT=<run dir>/stores` and `TMPDIR` set, from `src`:

```sh
python3 scripts/candidate_run.py --sha $EFS_GIT_ID --src <src> --faults <faults> --dir <new attempt dir> --transport tcp --skip <every group not wanted on this host> --copy-to <dir>   # --copy-to is needed by DC
```

Use `--skip`, not `--groups`: `--groups` selects rows and then runs every group those rows need. DC needs 52 cores and ptrace. Combine (the attempt records are in ORCD `~/build/cand3-tcp-2e855776f/attempts`, kept so the RDMA half can be added):

```sh
cd ~/build/cand3-tcp-2e855776f/node9900/src   # or any tree of the commit
A=$HOME/build/cand3-tcp-2e855776f/attempts
python3 scripts/candidate_run.py --combine $A/amd $A/n9901-short $A/n9900 $A/n9900-dc $A/f003-sit $A/f004-sk $A/f005-ot $A/f005-q6 $A/f006-k $A/f006-q6 $A/f011-hg --ignore $A/amd:K273 --incomplete-ok
```

Cleanup: the driver stops its own processes; remove run trees with `~/bin/edelete --force --delete`.

Attempts started and discarded, none with a recorded FAIL: the first launch on four hosts and amd (used `--groups`, so it ran the wrong groups), and a first node9900 attempt stopped during SC to move groups to idle hosts. Trees were pushed through the ORCD helper and `ssh`, not `ecopy`.

## Not checked

- The RDMA groups, Hh and Hi.
- The `ftruncate()` failure was seen once and not rerun; 30 of 33 soak events never ran, so SK says nothing about them. Its cause was not traced.
- The memory verdict of K183 and K198: the soak ended before it could give one.
- The amd Hc failures beyond the rerun passing; the `autofs` hang on fcstor006.
- Verdicts are the driver's; logs of passing groups were not read.
