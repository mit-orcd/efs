# Pre-candidate sweep, Nov 19

**Purpose:** find which of the 96 VERIFY and FIXED rows of section K would fail on today's devel, so the candidate is not frozen onto a known failure. **This sweep verifies nothing**: the tree is not a frozen candidate, no row changes status, and a PASS here is not an acceptance. Linked items: [K register](../alpha-1.0-2plus1-checklist.md#k-stage-1-known-defects-in-the-alpha-scope), [Stage 1 acceptance matrix](../stage1-acceptance-matrix-20261030.md).

**Verdict:** FAIL (three findings F1 to F3 and one load flake F4; see "Findings" and "Counts").

## Tested source and environment

- Source: devel `984751cf3833acc292df1a1b38b9fe04fa6f00ca` (`git archive` copy, no git metadata, so the identity gate is NOTRUN), built with `make -j16 all && make -j16 efsd` (gcc, `-O3`) on each host, `tests/faults/efsd` built by the gate scripts.
- Hosts, both through the shared ORCD socket, private loopback clusters only, ports 19450-19944, no other agent's gate was running at the start (checked `make_test_summary`, `/tmp/efs-merge*`): **fstor007** (96 cores, libfuse prefix `/tmp/efs-psw-fuse` with `lib64 -> $HOME/orcd/scratch/efs/orcd-test/deps/libfuse/lib`) and **node9900** (192 cores, `EFS_FUSE_PREFIX=/data1/efs/deps/libfuse`). Transport TCP, buffered FUSE, loopback quota 4G per daemon (topology `loopback-5`), five members, two FUSE clients.
- Raw logs: `~/efs-artifacts/precandidate-20261119/` (the home directory is shared by both hosts), one `.log`, `.meta` (host, start, end, seconds, rc, uptime) and `.rc` per run, with a `SHA256SUMS`. Not committed.
- Reproduction: copy the tree with `COPYFILE_DISABLE=1 git archive 984751cf3 | tar -x -C DIR`, build, then run the commands under "Runs" from `DIR`. `scripts/evidence/precandidate/run_one.sh NAME CMD...` records a run's log, rc, duration and uptime. Cleanup: `~/bin/edelete --force --delete DIR`.

## Runs

Each run is once, from the tree root, with `EFS_FUSE_PREFIX` set (and `TMPDIR` as noted). Duration is wall time; uptime is the load average at the start (`uptime`, 1/5/15 min).

| Run | Host | Command | Result | Seconds | Load at start |
| --- | --- | --- | --- | ---: | --- |
| P1 | fstor007 | `EFS_TEST_JOBS=8 make test-all` | stopped at the first `test-long` failure: `tests/test_w159_apply_wait.py` (finding F4); not a full gate | 3,232 | 2.3 |
| P1b | fstor007 | `EFS_TEST_JOBS=8 bash scripts/make_test_summary.sh` | 720 commands, 1 FAIL (`tests/test_report_stepdown.py`, finding F4), 3 NOTRUN (host limits), 1 OVERBUDGET | 855 | 8.8 |
| P1c | fstor007 | `python3 tests/test_report_stepdown.py` x2, `python3 tests/test_w159_apply_wait.py` x1 | 3 of 3 PASS alone | 49, 50, 56 | 3.0 to 4.8 |
| P2 | node9900 | `python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-5 --candidate 984751cf3833acc292df1a1b38b9fe04fa6f00ca --out OUT --work WORK --skip soak` (TMPDIR set to a directory of my own) | 20 gates: 16 PASS, 4 FAIL (`d4-progress`, `posix-durability`, `e1-manifest`/`e2-client-stop`/`d1-packing`: findings F1, F3), identity and topology NOTRUN | 3,038 | 3.5 |
| P2b, P2d | fstor007 | the same, `--gates posix-durability,e2-client-stop,d1-packing` (P2d with `TMPDIR` unset) | FAIL, FAIL (F1) | 148, 148 | 1.7, 1.3 |
| P2c | node9900 | the same, `--gates d4-progress` | FAIL (F3) | 1,377 | 1.6 |
| P2e | fstor007 | the same three gates with `TMPDIR=<work>/tmp` | PASS (F1 workaround) | 160 | 1.4 |
| P2f | fstor007 | the same, `--gates identity,e1-manifest`, `TMPDIR=<work>/tmp` | e1-manifest PASS, identity NOTRUN (no git identity) | about 30 | 1.4 |
| P3 | fstor007 | `bash tests/sanitizer_check.sh asan` | PASS, 82 run, 0 failed | 593 | 10.3 |
| P4 | fstor007 | `bash tests/sanitizer_check.sh tsan` | PASS, 68 run, 0 failed | 836 | 2.2 |
| P5 | node9900 | `python3 scripts/decoder_check.py --jobs 8` (`make decoder-check` runs it with `--jobs 2`) | PASS, 26 of 26 targets rc 0 (gcc, no clang on the hosts); evidence in `~/efs-artifacts/decoder-check/run-vpduyd6r` | 7,240 | 3.6 |
| P6, P6b, P6c, P6d | fstor007 | `bash scripts/evidence/k05/k05_session_fence_gate.sh . /tmp/efs-psw-k05 19500` (P6c with `TMPDIR` unset, P6d with `K05_POSIX_JOBS=1`) | FAIL x4 (F2) | 67, 66, 66, 85 | 2.4, 1.1, 1.6, 1.7 |
| P7 | fstor007 | `python3 tests/live/e2_peer_stop_loop.py --runs 10 --port-base 19450` | PASS 10/10, longest revoke 6.3 s | 122 | 2.6 |
| P8 | fstor007 | `python3 scripts/evidence/task-he/k133_run.py 900 60` | PASS: 124,649 acknowledged rewrites, 0 errors, store 11 MiB per member at the end, peak 92 MiB | 909 | 5.3 |
| P9a | fstor007 | `python3 scripts/evidence/task-gh/k137_shared.py --mounts 2 --threads 12 --files 12 --seconds 22` | VERDICT PASS | 29 | 10.8 |
| P9b | fstor007 | `python3 scripts/evidence/task-gh/k137_shared.py --mounts 16 --threads 2 --files 1 --seconds 300` | VERDICT PASS | 314 | 8.2 |
| P10 | fstor007 | `python3 scripts/evidence/task-gh/k132_load.py --tree . --workload pause --seconds 30` | PASS: 10,183 records, 0 errors, 0 calls over 2 s, readback exact | 35 | 7.8 |

The P2 gates that passed: `b-checks`, `posix-core`, `posix-extras`, `posix-2client`, `append-failover`, `k14-torn-read`, `k13-tickets`, `fragment-integrity`, `gc-reclamation` (with `gc-put-barrier`), `ao-readdir`, `d5-expiry`, `b6-member-down`, `e3-turnover`, `a13-node-addition`, `c5-protocol-live`, `d3-efs-load`, `e4-scale`. Not run: `soak` (the owed soak rows are REAL).

## Findings

None is fixed here; the coordinator opens rows.

**F1. The `qualify.py` loopback stop gates fail when the caller's `TMPDIR` is not the work directory's.** Reproducer: P2b/P2d (3 of 3 runs, plus P2) fail `posix-durability`, `e2-client-stop`, `d1-packing` and `e1-manifest` with `Stop refused; mount and daemon retained` (rc 3 from `efs_stop_client`), and `identity` reports "no efs-fuse controls this mount". Cause found: `scripts/qualify.py:396` starts daemons and mounts with `TMPDIR=<work>/tmp`; since `cac172b6b` the stop-control socket path is `$TMPDIR/efs-control-<hash>.sock` (`include/efs/tmpdir.h`, `src/client/stop_control.h:90`), and the gate runs `efs-fuse --stop` with the caller's own `TMPDIR` (set or unset), so `connect` fails. P2e and P2f (run with `TMPDIR=<work>/tmp`, work directory not yet existing) PASS all four gates. A harness defect (TEST), not a product defect, but it fails every loopback stop gate of the candidate run unless fixed or worked around. Logs: `P2*`, `P2e*`, `P2f*`.

**F2. The K5 gate's POSIX step fails deterministically on devel.** Reproducer: P6, P6b, P6c, P6d (4 of 4, also with `K05_POSIX_JOBS=1`): `CHECK posix-core-A FAIL ... 217/218`, `FAIL flock_unlock_on_close  LOCK_EX after other fd close: [Errno 11] Resource temporarily unavailable`; the fence checks themselves all pass and the gate ends `GATE FAIL (1)`. The same POSIX suite passes in P2 `posix-core` (218/218, qualify mounts). Not diagnosed further; K120 (blocking FLOCK retry) is the nearest open row. Logs: `P6*`.

**F3. The D4 gate fails on `ENOSPC` on a five-member loopback cluster.** Reproducer: P2 and P2c (`--gates d4-progress`, 2 of 2 runs; the first, misconfigured run also failed): 18 of 585,590 `load create` calls fail with `[Errno 28] No space left on device` while each member holds only about 1.17 GiB of its 4 G quota; foreground operations, RSS and KV bounds pass, `pack_backlog_max` 117,647. The unit-size `tests/test_d4_progress.py` passes in P1b. Owed rows: K105 (D4). Logs: `P2c-qualify/gates/d4-progress/`.

**F4. Two bounded-latency tests failed once under gate load.** `tests/test_report_stepdown.py`: write and fsync max 3.46 s against a 3.0 s bound in P1b (load average 8.8 to 15), 2 of 2 PASS alone (P1c). `tests/test_w159_apply_wait.py`: `AssertionError: timeouts {1: 4, ...}` in P1 (serial `make test-all`, load average 18), PASS in P1b and P1c. Both look like load flakes (1 failure in 3 runs each), not reproduced. Also: `make test-all` stops at the first `test-long` failure, so a full verdict needs `scripts/make_test_summary.sh`.

**O1.** `tests/test_k110_barrier_history.py` ran 10.6 s against its 10 s budget (OVERBUDGET, K110 is OPEN). **O2.** P7 run 10: clean-unmount revoke 6.3 s with a loaded peer (K112 records 3.5 to 4.7 s as the remaining case); the stop passed.

## Counts

**Rows: 96 (VERIFY and FIXED). LOOPBACK 51: PASS 48, PASS\* 1, FAIL 2. REAL 45** (NOTRUN, with a loopback proxy where one exists). Failing LOOPBACK rows: K5 (F2), K105 (F3). PASS\*: K11 (F1). Findings F1 to F4 and observations O1, O2 are listed above.

Result values: PASS = the named runs passed once; PASS\* = passes only with the F1 workaround; FAIL = failed in every run (see Findings); NOTRUN = REAL, needs distinct hosts, RDMA, orcd-mini or the frozen candidate; PENDING = still running when the page was written.

## Table

LOOPBACK means the owed gate, or the named test or driver that stands for it, runs on a private loopback cluster on fstor007 or node9900; the formal acceptance still needs the frozen candidate. REAL rows list the loopback proxy that ran, which verifies nothing. "Owed" quotes the row page's `Owed` line (cut at about 260 characters); where the page has none, the matrix or the stated default. Commands name the run in "Runs" above (P1b is the full gate, so every test under `tests/` is in it).

| Row | State | Owed (quoted) | Class | Command / loopback proxy | Result |
| --- | --- | --- | --- | --- | --- |
| [K1](../k/K001.md) | VERIFY | "Retained orcd-mini `stop.sh` and blocked-handler qualification (coordinator); nuc stop evidence is summary-only." | REAL: orcd-mini `stop.sh` (devops patch k01b) | proxy on loopback: P1b stuck-worker/blocked-stderr tests PASS | NOTRUN |
| [K2](../k/K002.md) | VERIFY | "`c5-protocol-live` tag refusals in every cell and decision BT-1; F5 ran 26/26 on the candidate with gcc only (fstor007 has no clang)." | LOOPBACK | P5 `python3 scripts/decoder_check.py --jobs 8`; P2 `c5-protocol-live` PASS | PASS |
| [K4](../k/K004.md) | VERIFY | "`c5-protocol-live` `wire` refusals (undeclared, older, bad-magic) on every member of every cell." | LOOPBACK | P1b (`tests/test_declaration_gate_handler.py`, `./tests/test_declaration_gate`); P2 `c5-protocol-live` | PASS |
| [K5](../k/K005.md) | VERIFY | "Partitioned-client and leader-change barrier gates (W72, not run in batch D); fresh raw fence qualification (H14 2/2 PASS on TCP and RDMA Nov 10, RDMA transport not in kept logs)." | LOOPBACK | P6 `bash scripts/evidence/k05/k05_session_fence_gate.sh . /tmp/efs-psw-k05 19500` (4 runs, 4 FAIL); P2 `c5-protocol-live` PASS (finding F2) | FAIL |
| [K6](../k/K006.md) | VERIFY | "Distinct-host and RDMA decoder qualification; H3 not run on RDMA." | REAL: distinct hosts, RDMA | proxy on loopback: P1b `test_w130_dir_fault.py` PASS | NOTRUN |
| [K11](../k/K011.md) | VERIFY | "Cells `e1-manifest`, `e4-scale`, `posix-durability` with no rc=-9; decision BT-2 on the NFS/macOS diagnosis." | LOOPBACK | P2 `gc-reclamation` (incl. `gc-put-barrier`), `e4-scale` PASS; `e1-manifest`, `posix-durability` PASS only with F1 workaround (P2f, P2e) (finding F1) | PASS* |
| [K12](../k/K012.md) | VERIFY | "Live W58 exclusive-create and lost-reply recheck (coordinator); H9 exclusive create passed but the lost-reply recheck was not run." | REAL: distinct hosts (H9) with lost-reply injection | proxy on loopback: none | NOTRUN |
| [K13](../k/K013.md) | VERIFY | "Live abandoned-upload collection, RDMA and distinct-host acceptance." | REAL: RDMA, distinct hosts | proxy on loopback: P2 `k13-tickets` PASS | NOTRUN |
| [K14](../k/K014.md) | VERIFY | "Orcd-mini and multi-host torn-read gate." | REAL: orcd-mini, multi-host | proxy on loopback: P2 `k14-torn-read` PASS | NOTRUN |
| [K15](../k/K015.md) | VERIFY | "Lost-reply mode on distinct hosts, a cold-remount read, the historical W52 A/B. Batch R passed W52 20k and step-down 8k on distinct hosts, TCP and RDMA, 12 of 12. Kill modes: K110. Blocks alpha." | REAL: distinct hosts, RDMA, kill modes | proxy on loopback: P2 `append-failover` PASS | NOTRUN |
| [K16](../k/K016.md) | VERIFY | "RDMA cells reading through the checked GET (decision BT-3) and the hardware gates on a fresh-format candidate." | REAL: RDMA cells, fresh-format candidate | proxy on loopback: P2 `fragment-integrity` PASS; P1b `test_get_integrity.py` PASS | NOTRUN |
| [K17](../k/K017.md) | VERIFY | "The coordinator's decision on the `pub-stale` criterion, and decision BT-4 on the unnamed gates." | REAL: orcd-mini 3,600 s run | proxy on loopback: none | NOTRUN |
| [K18](../k/K018.md) | VERIFY | "The fold/GC hardware gate on distinct RDMA hosts (IOR cold verification, hardscan)." | REAL: distinct RDMA hosts, nine-host IOR | proxy on loopback: P2 `gc-reclamation` PASS | NOTRUN |
| [K19](../k/K019.md) | VERIFY | "The final-drain and lost-ledger reconciliation gate on the alpha profile; decision BT-5." | LOOPBACK | P1b (`./tests/test_reclaim`, `test_store_gc`, `test_meta_apply`); P2 `gc-reclamation` | PASS |
| [K20](../k/K020.md) | VERIFY | "Real-host capacity and protection-debt acceptance." | REAL: distinct hosts | proxy on loopback: P2 `b-checks` PASS | NOTRUN |
| [K21](../k/K021.md) | VERIFY | "Rerun the original W119 RDMA, query and blocked-stop gates (the seven-client shape with query load); W65 beyond TCP." | REAL: distinct RDMA hosts, seven clients | proxy on loopback: none | NOTRUN |
| [K22](../k/K022.md) | VERIFY | "Snapshot-import bound at production caps; the H15 import rerun after the snapshot-import memory fix (the Nov 10 run never reached the import path); RDMA." | REAL: 6 h plateau, real hosts, RDMA | proxy on loopback: P1b `test_k22_snapshot_import.py` PASS (test window, not production) | NOTRUN |
| [K28](../k/K028.md) | FIXED | "Raw revalidation incomplete; W154 rebuild-on-return NOTRUN on multi-host, RDMA, direct I/O. D46 item 2 (all 13 fcstor nodes) is the first live >5-node proof (matrix)" | REAL: 13-node run | proxy on loopback: P2 `a13-node-addition` PASS (3 to 5 members) | NOTRUN |
| [K29](../k/K029.md) | VERIFY | "RDMA append qualification and sustained load (S1); no global performance acceptance." | REAL: RDMA, 4.5 h soak | proxy on loopback: P2 `append-failover` PASS | NOTRUN |
| [K31](../k/K031.md) | FIXED | "None stated (orcd-mini suites recorded PASS). Every RDMA cell exercises RDMA clients (matrix)" | REAL: RDMA cells | proxy on loopback: none | NOTRUN |
| [K33](../k/K033.md) | VERIFY | "Addition under client load (H10, not run), cross-subnet (not coverable on the batch D hosts), RDMA and orcd-mini live gates; the fatal-read subfinding stays OPEN." | REAL: load addition, cross-subnet, RDMA, orcd-mini | proxy on loopback: P2 `a13-node-addition` PASS | NOTRUN |
| [K34](../k/K034.md) | VERIFY | "Live multi-host stop under load; `b6-member-down` cascade in cell `rdma-4x1`." | REAL: multi-host stop under load | proxy on loopback: P1b `test_k34_stop_put.py`, `test_k33_payload.py` PASS | NOTRUN |
| [K35](../k/K035.md) | VERIFY | "Wider distinct-host and RDMA stripe-durability acceptance; the raw TCP FIN-counter limitation remains (Oct 29 follow-up)." | REAL: distinct hosts, RDMA | proxy on loopback: P1b `test_k35_fsync_degraded.py` PASS | NOTRUN |
| [K36](../k/K036.md) | VERIFY | "Distinct-host recovery gate on the current profile (batch D ran single host); the fatal-read subfinding stays OPEN. Power loss is decided (D45: deferred with K23/W71), not owed." | REAL: distinct hosts, RDMA | proxy on loopback: P1b `test_k36_segment_recovery.py` PASS | NOTRUN |
| [K37](../k/K037.md) | VERIFY | "Distinct-host segment rebuild acceptance (multi-host, RDMA, orcd-mini)." | REAL: distinct hosts, RDMA, orcd-mini | proxy on loopback: P1b `test_k37_segment_rebuild.py` PASS | NOTRUN |
| [K38](../k/K038.md) | VERIFY | "The orcd-mini `ior hard` rerun (O1) on a build that contains wave 91 (the user confirms a redeploy first), then the user's acceptance." | REAL: orcd-mini ior hard (O1), user confirms redeploy | proxy on loopback: P1b `test_k38_shared_chunk_pressure.py` PASS | NOTRUN |
| [K39](../k/K039.md) | VERIFY | "Live multi-host stop, RDMA and orcd-mini checks; the K33 payload read EIO stays a separate item." | REAL: multi-host, RDMA, orcd-mini | proxy on loopback: P1b `test_k35_fsync_degraded.py` PASS; P2 `b6-member-down` PASS | NOTRUN |
| [K40](../k/K040.md) | VERIFY | "Real-cluster and RDMA two-client shared-chunk acceptance, and a diagnosis of the orcd-mini O1 failure." | REAL: real cluster, RDMA | proxy on loopback: P1b `test_k38_shared_chunk_pressure.py --clients 2` PASS | NOTRUN |
| [K41](../k/K041.md) | VERIFY | "Live multi-host, RDMA and orcd-mini gates (the test-defect fix `fd50deb31` is merged, wave 71)." | REAL: multi-host, RDMA, orcd-mini | proxy on loopback: P1b `test_k41_packer_placement.py` PASS | NOTRUN |
| [K42](../k/K042.md) | VERIFY | "Only the rerun on the frozen candidate. Batch R (devel `60c9fcdad`): the 4-member RDMA gate passed 3 of 3, 24 of 24 unmount revokes `rc=0`, longest 539 ms." | LOOPBACK | P7 `python3 tests/live/e2_peer_stop_loop.py --runs 10 --port-base 19450` (10/10); P1b `tests/test_k42_reap_owed.py` (longest revoke 6.3 s in run 10) | PASS |
| [K43](../k/K043.md) | VERIFY | "The four-hour RDMA soak. Batch R: the coordinator-kill test passed 3 of 3 over RDMA (transport line changed by `k43-rdma-variant.cmds`) and 6 of 6 on TCP as shipped." | REAL: 4 h RDMA soak | proxy on loopback: P1b `test_k43_coordinator_kill.py` PASS (TCP) | NOTRUN |
| [K44](../k/K044.md) | VERIFY | "Merged-candidate qualification and the cold-query cases (INCOMPLETE); H10 was not run." | REAL: distinct hosts (H10), cold query | proxy on loopback: P2 `a13-node-addition` PASS | NOTRUN |
| [K45](../k/K045.md) | FIXED | "F1 `./tests/test_raft` (`test_snapshot_rejects_delayed_compacted_prefix`); H15 snapshot import with `grep -rl 'storage fenced'` printing nothing (matrix)" | LOOPBACK | P1b (`./tests/test_raft`, `tests/test_get_integrity.py`, `tests/test_k36_segment_recovery.py`) | PASS |
| [K46](../k/K046.md) | FIXED | "F1 `./tests/test_raft` resync-election guard cases; H3 `tests/test_w130_dir_fault.py` as live confirmation (matrix)" | LOOPBACK | P1b (`./tests/test_raft`, `tests/test_get_integrity.py`, `tests/test_k36_segment_recovery.py`) | PASS |
| [K47](../k/K047.md) | FIXED | "F1 `tests/test_get_integrity.py` (six orders) and `tests/test_k36_segment_recovery.py`; H4/H5 member-return reads exact, no EIO (matrix)" | LOOPBACK | P1b (`./tests/test_raft`, `tests/test_get_integrity.py`, `tests/test_k36_segment_recovery.py`) | PASS |
| [K48](../k/K048.md) | VERIFY | "The W130 storm gate on the frozen candidate and the K74 ORCD live listing; the original incident stays unattributed." | LOOPBACK | P1b (`tests/test_w130_dir_fault.py`, `tests/test_dir_migrate_visibility.py`) (K74 ORCD listing part is REAL) | PASS |
| [K49](../k/K049.md) | VERIFY | "Integrated-candidate acceptance; which daemon entries upgraded to RDMA in the O8 run is not captured." | REAL: real HCA with sanitizers | proxy on loopback: P3 `rdma_handler_alignment` in asan-check PASS (no HCA exercised) | NOTRUN |
| [K50](../k/K050.md) | VERIFY | "Broader W159 latency and RDMA, multi-host and integrated acceptance." | REAL: RDMA, multi-host | proxy on loopback: P1b `test_dir_ops_busy.py` PASS | NOTRUN |
| [K54](../k/K054.md) | FIXED | "Blocks alpha until qualified live (D46 item 6). orcd-mini real-host stage NOTRUN (node9900 RDMA client, clean stop of node9901, unmount, restart, read back) (matrix)" | REAL: orcd-mini O5, distinct hosts | proxy on loopback: P2 `e2-client-stop`, `b6-member-down` PASS (with F1 workaround for e2) | NOTRUN |
| [K55](../k/K055.md) | FIXED | "None stated beyond the original real-RDMA full gate; `b6-member-down` slow mode in each RDMA cell re-runs the failing case (matrix)" | REAL: RDMA cells | proxy on loopback: P2 `b6-member-down` PASS | NOTRUN |
| [K61](../k/K061.md) | FIXED | "none recorded on the row page (candidate regression)" | LOOPBACK | P1b `scripts/make_test_summary.sh` (720 commands) | PASS |
| [K62](../k/K062.md) | FIXED | "core 218/218 and peer 72/72 on ORCD TCP/RDMA, i.e. `posix-core` and `posix-2client` in every cell (matrix)" | REAL: every ORCD cell, TCP and RDMA | proxy on loopback: P2 `posix-core`, `posix-2client` PASS | NOTRUN |
| [K63](../k/K063.md) | FIXED | "Same as K62 (matrix)" | REAL: every ORCD cell | proxy on loopback: P2 `posix-core`, `posix-2client` PASS | NOTRUN |
| [K64](../k/K064.md) | FIXED | "Same as K62 (matrix)" | REAL: every ORCD cell | proxy on loopback: P2 `posix-core`, `posix-2client` PASS | NOTRUN |
| [K66](../k/K066.md) | FIXED | "Blocks alpha pending a live append stress (matrix)" | REAL: distinct hosts H9 | proxy on loopback: P1b PASS | NOTRUN |
| [K69](../k/K069.md) | FIXED | "Blocks alpha pending a live extend-EOF stress (matrix)" | REAL: distinct hosts H9 | proxy on loopback: P1b PASS | NOTRUN |
| [K70](../k/K070.md) | FIXED | "Blocks alpha pending live qualification (create race stress) (matrix)" | REAL: distinct hosts H9 | proxy on loopback: P1b PASS | NOTRUN |
| [K72](../k/K072.md) | FIXED | "Gate still owed: exclusive-host native `test-all`, literal matched D4 kit, TSan on the merged tree, real-HCA TCP/RDMA repeats (matrix)" | REAL: exclusive host, real HCA | proxy on loopback: P1b PASS; P4 tsan PASS | NOTRUN |
| [K74](../k/K074.md) | FIXED | "Blocks alpha pending the coordinator gate and a live listing run on the merged source (matrix)" | REAL: distinct hosts H8 | proxy on loopback: P2 `ao-readdir` PASS | NOTRUN |
| [K75](../k/K075.md) | FIXED | "Blocks alpha pending a live migration run on the merged source (matrix)" | REAL: distinct hosts H8 | proxy on loopback: P2 `ao-readdir` PASS | NOTRUN |
| [K79](../k/K079.md) | FIXED | "none recorded on the row page (candidate regression: full gate and sanitizer lanes)" | LOOPBACK | P1b `scripts/make_test_summary.sh` (720 commands) | PASS |
| [K80](../k/K080.md) | FIXED | "none recorded on the row page (candidate regression: full gate and sanitizer lanes)" | LOOPBACK | P1b `scripts/make_test_summary.sh` (720 commands) | PASS |
| [K81](../k/K081.md) | FIXED | "none recorded on the row page (candidate regression: full gate and sanitizer lanes)" | LOOPBACK | P1b `scripts/make_test_summary.sh` (720 commands) | PASS |
| [K82](../k/K082.md) | FIXED | "none recorded on the row page (candidate regression: full gate and sanitizer lanes)" | LOOPBACK | P1b; P4 `tests/sanitizer_check.sh tsan` (68/68); P3 `asan` (82/82) | PASS |
| [K83](../k/K083.md) | FIXED | "none recorded on the row page (candidate regression: full gate and sanitizer lanes)" | LOOPBACK | P1b; P4 `tests/sanitizer_check.sh tsan` (68/68); P3 `asan` (82/82) | PASS |
| [K84](../k/K084.md) | FIXED | "none recorded on the row page (candidate regression: full gate and sanitizer lanes)" | LOOPBACK | P1b; P4 `tests/sanitizer_check.sh tsan` (68/68); P3 `asan` (82/82) | PASS |
| [K85](../k/K085.md) | FIXED | "none recorded on the row page (candidate regression: full gate and sanitizer lanes)" | LOOPBACK | P1b `scripts/make_test_summary.sh` (720 commands) | PASS |
| [K86](../k/K086.md) | FIXED | "none recorded on the row page (candidate regression: full gate and sanitizer lanes)" | LOOPBACK | P1b `scripts/make_test_summary.sh` (720 commands) | PASS |
| [K87](../k/K087.md) | FIXED | "none recorded on the row page (candidate regression: full gate and sanitizer lanes)" | LOOPBACK | P1b `scripts/make_test_summary.sh` (720 commands) | PASS |
| [K88](../k/K088.md) | FIXED | "none recorded on the row page (candidate regression: full gate and sanitizer lanes)" | LOOPBACK | P1b `scripts/make_test_summary.sh` (720 commands) | PASS |
| [K89](../k/K089.md) | FIXED | "none recorded on the row page (candidate regression: full gate and sanitizer lanes)" | LOOPBACK | P1b `scripts/make_test_summary.sh` (720 commands) | PASS |
| [K90](../k/K090.md) | FIXED | "none recorded on the row page (candidate regression: full gate and sanitizer lanes)" | LOOPBACK | P1b `scripts/make_test_summary.sh` (720 commands) | PASS |
| [K91](../k/K091.md) | FIXED | "none recorded on the row page (candidate regression: full gate and sanitizer lanes)" | LOOPBACK | P1b `scripts/make_test_summary.sh` (720 commands) | PASS |
| [K92](../k/K092.md) | FIXED | "none recorded on the row page (candidate regression: full gate and sanitizer lanes)" | LOOPBACK | P1b `scripts/make_test_summary.sh` (720 commands) | PASS |
| [K93](../k/K093.md) | FIXED | "none recorded on the row page (candidate regression: full gate and sanitizer lanes)" | LOOPBACK | P1b; P4 `tests/sanitizer_check.sh tsan` (68/68); P3 `asan` (82/82) | PASS |
| [K94](../k/K094.md) | FIXED | "none recorded on the row page (candidate regression: full gate and sanitizer lanes)" | LOOPBACK | P1b `scripts/make_test_summary.sh` (720 commands) | PASS |
| [K95](../k/K095.md) | FIXED | "none recorded on the row page (candidate regression: full gate and sanitizer lanes)" | LOOPBACK | P1b `scripts/make_test_summary.sh` (720 commands) | PASS |
| [K96](../k/K096.md) | FIXED | "none recorded on the row page (candidate regression: full gate and sanitizer lanes)" | LOOPBACK | P1b `scripts/make_test_summary.sh` (720 commands) | PASS |
| [K97](../k/K097.md) | FIXED | "none recorded on the row page (candidate regression: full gate and sanitizer lanes)" | LOOPBACK | P1b; P4 `tests/sanitizer_check.sh tsan` (68/68); P3 `asan` (82/82) | PASS |
| [K98](../k/K098.md) | FIXED | "none recorded on the row page (candidate regression: full gate and sanitizer lanes)" | LOOPBACK | P1b; P4 `tests/sanitizer_check.sh tsan` (68/68); P3 `asan` (82/82) | PASS |
| [K99](../k/K099.md) | FIXED | "none recorded on the row page (candidate regression: full gate and sanitizer lanes)" | LOOPBACK | P1b; P4 `tests/sanitizer_check.sh tsan` (68/68); P3 `asan` (82/82) | PASS |
| [K100](../k/K100.md) | FIXED | "none recorded on the row page (candidate regression: full gate and sanitizer lanes)" | LOOPBACK | P1b `scripts/make_test_summary.sh` (720 commands) | PASS |
| [K101](../k/K101.md) | FIXED | "none recorded on the row page (candidate regression: full gate and sanitizer lanes)" | LOOPBACK | P1b `scripts/make_test_summary.sh` (720 commands) | PASS |
| [K102](../k/K102.md) | VERIFY | "The clean stop on orcd-mini on the fixed candidate." | REAL: orcd-mini clean stop on the candidate | proxy on loopback: P1b `test_k102_removed_inode_flush.py` PASS | NOTRUN |
| [K103](../k/K103.md) | FIXED | "none recorded on the row page (candidate regression: full gate and sanitizer lanes)" | LOOPBACK | P1b `scripts/make_test_summary.sh` (720 commands) | PASS |
| [K104](../k/K104.md) | FIXED | "none recorded on the row page (candidate regression: full gate and sanitizer lanes)" | LOOPBACK | P1b `scripts/make_test_summary.sh` (720 commands) | PASS |
| [K105](../k/K105.md) | VERIFY | "A `candidate-gone` line observed in a run, or the next sighting explained; the wave 73 TSan-lane sighting on amd is still being checked against the inferred cause." | LOOPBACK | P2/P2c `qualify.py ... --gates d4-progress` (3 runs, 3 FAIL, ENOSPC); P1b `tests/test_d4_progress.py` PASS (finding F3) | FAIL |
| [K107](../k/K107.md) | FIXED | "none recorded on the row page (candidate regression: full gate and sanitizer lanes)" | LOOPBACK | P1b; P4 `tests/sanitizer_check.sh tsan` (68/68); P3 `asan` (82/82) | PASS |
| [K108](../k/K108.md) | VERIFY | "The S2 method with the RSS bound checked through drain, a production-scale recheck, a kill before the snapshot record, an audit of non-apply writers." | REAL: production caps, 4 h stall, fcstor-class hosts | proxy on loopback: P1b `test_follower_bound` PASS | NOTRUN |
| [K109](../k/K109.md) | VERIFY | "The S2 method gate with clean unmounts during the stall at production caps; distinct hosts (the fix ran on xorinox with three private members on loopback)." | REAL: distinct hosts, production caps | proxy on loopback: P1b/P3 `test_k109_stalled_member_unmount.py` PASS | NOTRUN |
| [K112](../k/K112.md) | VERIFY | "Only the candidate rerun: batch R passed 60 of 60 RDMA stops (longest revoke 245 ms). Revokes of 3.5 to 4.7 s under a live writer remain, not addressed." | LOOPBACK | P7 (10/10); P1b `tests/test_append_cleanup.c`, `tests/test_k42_peer_stop_open.py` (longest revoke 6.3 s, see O3) | PASS |
| [K113](../k/K113.md) | VERIFY | "The production snapshot window (512 MiB), distinct hosts and RDMA; whether a member converges when the leader keeps moving to newer images (a late ack for an older image is dropped); the FAIL state is row K119." | REAL: production 512 MiB window, distinct hosts, RDMA | proxy on loopback: P1b `test_k22_snapshot_import.py` PASS | NOTRUN |
| [K116](../k/K116.md) | FIXED | "none recorded on the row page (candidate regression: full gate and sanitizer lanes)" | LOOPBACK | P1b `scripts/make_test_summary.sh` (720 commands) | PASS |
| [K117](../k/K117.md) | FIXED | "none recorded on the row page (candidate regression: full gate and sanitizer lanes)" | LOOPBACK | P1b `scripts/make_test_summary.sh` (720 commands) | PASS |
| [K118](../k/K118.md) | VERIFY | "A real run of a rebuild whose target leads the mark's group (only stubs ran); the length check answers INVAL on an export with a non-default chunk size until a client PUT sets the geometry." | REAL: a real rebuild whose target leads the mark group (no harness) | proxy on loopback: P1b `test_rebuild_local_authority.py` PASS (stubs only, as the row says) | NOTRUN |
| [K119](../k/K119.md) | FIXED | "A live failed-import run and a SIGKILL restart in the middle of an import on the candidate. The case of a dirty member at the image's own index is K127." | REAL: live failed-import and SIGKILL mid-import (no harness) | proxy on loopback: P1b `test_snap_import_pump`, `test_raft_store` PASS | NOTRUN |
| [K123](../k/K123.md) | FIXED | "Nothing. The status signature was never reproduced (0 of 120 runs); its cause rests on the status text of the wave 80 lane." | LOOPBACK | P1b; P4 `tests/sanitizer_check.sh tsan` (68/68); P3 `asan` (82/82) | PASS |
| [K124](../k/K124.md) | FIXED | "Nothing." | LOOPBACK | P1b; P4 `tests/sanitizer_check.sh tsan` (68/68); P3 `asan` (82/82) | PASS |
| [K128](../k/K128.md) | FIXED | "Verification on the candidate; the forced worst case waits 76.7 s for EBUSY (no deadline on this path); a kill or leader change inside a utimens was reasoned from the code only." | LOOPBACK | P1b (`tests/test_k128_utimens_writer.py`, `test_k130_rewrite_after_span.py`, `test_put_window_callers.py`, `test_put_stream_sweep.c`/`test_recovery_stream_sweep.py`) | PASS |
| [K130](../k/K130.md) | FIXED | "The first REPORT of a rewrite over a span should carry the right base (fsync 5.3 ms against 2.0 ms for a plain rewrite today); a run with a fault or a leader change during the pull." | LOOPBACK | P1b (`tests/test_k128_utimens_writer.py`, `test_k130_rewrite_after_span.py`, `test_put_window_callers.py`, `test_put_stream_sweep.c`/`test_recovery_stream_sweep.py`) | PASS |
| [K132](../k/K132.md) | FIXED | "A test of the hashed CREATE routing (two mutants survive; it waits for K128, which shares the code); at 64 threads a fence took 23 s on devel and on the fix alike, not explained." | LOOPBACK | P10 `k132_load.py --workload pause --seconds 30` (0 errors, 0 calls over 2 s); P1b `tests/test_append_owner_guard.py` | PASS |
| [K133](../k/K133.md) | FIXED | "Verification on the candidate; rows K139 (delete from any connection) and K140 (stream certificates never removed); N7: a 64-file spread peaks at 2,537 fragment files per member." | LOOPBACK | P8 `k133_run.py 900 60` (124,649 acked rewrites, 0 errors, store 11 MiB at end, peak 92 MiB); P1b `tests/test_k133_orphan_bodies.py` | PASS |
| [K135](../k/K135.md) | FIXED | "A live reproduction on devel (the w123 branch saw it in the B6 room claimant; the driver here read back exact data in all three modes); verification on the candidate." | LOOPBACK | P1b (`tests/test_k128_utimens_writer.py`, `test_k130_rewrite_after_span.py`, `test_put_window_callers.py`, `test_put_stream_sweep.c`/`test_recovery_stream_sweep.py`) | PASS |
| [K137](../k/K137.md) | FIXED | "K129 design 2; verification on the candidate; order across nodes when the two groups have different leaders (K142)." | LOOPBACK | P9a `k137_shared.py --mounts 2 --threads 12 --files 12 --seconds 22` VERDICT PASS; P1b `tests/test_k137_foreign_hold.py` | PASS |
| [K140](../k/K140.md) | FIXED | "Nothing for alpha; the sweep reads the whole directory on each seal that misses the sealed cache (7.9 ms at 50,000 files), not measured in a real 2,058-shard revoke." | LOOPBACK | P1b (`tests/test_k128_utimens_writer.py`, `test_k130_rewrite_after_span.py`, `test_put_window_callers.py`, `test_put_stream_sweep.c`/`test_recovery_stream_sweep.py`) | PASS |
| [K142](../k/K142.md) | FIXED | "Order across nodes when the two groups have different leaders (per node only, not run); more than 16 mounts; the cost is K143; the BUSY probe answers." | LOOPBACK | P9b `k137_shared.py --mounts 16 --threads 2 --files 1 --seconds 300` VERDICT PASS; P1b `tests/test_k142_ordered_wait.py` | PASS |

## Not run

- All 45 REAL rows (distinct hosts, RDMA, orcd-mini, 4 h and 6 h soaks, production-scale snapshot import, 13-node run, real HCA sanitizers). The loopback proxies in the table are regression signals only.
- `soak` (the loopback soak is a rehearsal, not the owed 4 h RDMA soak) and `make leak-check` (no row is owed it).
- K22/K108/K113 production-window snapshot import (`scripts/evidence/k22/k22_snapshot_import.sh`, hours); K119 live failed-import and SIGKILL mid-import, K118 real rebuild: no harness exists on devel.
- `make test-all` as one command (it stops at its first failure, see F4); the full gate ran as `scripts/make_test_summary.sh` once, with one rerun of each failing test.
- No distinct-host or RDMA run; no run on a frozen candidate.
