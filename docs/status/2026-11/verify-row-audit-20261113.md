# VERIFY-row audit — 2026-11-13

- Source: devel `8a70eb7c8ddf42ed7c576f344baa26117e5da78b`; isolated clone branch `audit/verify-rows-20261113`. No product changes.
- Host: `Mac`, macOS arm64 (Darwin 25.6.0), Apple clang 21; no Linux FUSE, orcd-mini, RDMA or shared cluster used.
- Scope: all 40 rows with literal `- State: VERIFY` in `docs/status/k/K*.md`. This is a row audit, not release qualification.
- Raw output: `/Users/mike/Documents/Codex/artifacts/verify-rows-20261113/`, outside Git; logs include source, host, command and return code. The first three logs were copied byte-for-byte from `/private/tmp/efs-verify-rows-20261113/` and verified with SHA-256 before the report path changed; originals remain.

| Row | Pinned devel result | Documented reproducer | Outstanding gate |
|---|---|---|---|
| [K001](../k/K001.md) | NOTRUN on this host | Stuck-worker test on an EFS_FAULTS daemon; blocked-record and blocked-stderr tests (fail on the pre-fix daemon). | Retained orcd-mini stop.sh and blocked-handler qualification (coordinator); nuc stop evidence is summary-only. |
| [K002](../k/K002.md) | PASS, scoped source-copy only; decoder gates NOTRUN | tests/test_decoder_inputs.py, tests/test_decoder_refusal.py, make decoder-check (F5, 26 targets). | c5-protocol-live tag refusals in every cell and decision BT-1; F5 ran 26/26 on the candidate with gcc only (fstor007 has no clang). |
| [K004](../k/K004.md) | PASS, scoped local test; full row VERIFY | ./tests/test_declaration_gate and tests/test_declaration_gate_handler.py. | c5-protocol-live wire refusals (undeclared, older, bad-magic) on every member of every cell. |
| [K005](../k/K005.md) | PASS, scoped mtime capture; full row VERIFY | scripts/evidence/k05/k05_session_fence_gate.sh; scripts/reviews/k05_mtime_fence_capture.py. | Partitioned-client and leader-change barrier gates (W72, not run in batch D); fresh raw fence qualification (H14 2/2 PASS on TCP and RDMA Nov 10, RDMA transport not in kept logs). |
| [K006](../k/K006.md) | NOTRUN on this host | H3 W130 one-replica dir fault gate (loopback 6/6 PASS, TCP 3/3 in batch D); efs-mgmt raft-resync recovers. | Distinct-host and RDMA decoder qualification; H3 not run on RDMA. |
| [K011](../k/K011.md) | NOTRUN on this host | none for the historical trigger (unisolated); acceptance only: F4 gc-reclamation failed server PUT barrier case (driver case gc-put-barrier, --put-barrier-fault), an injected fault. | Cells e1-manifest, e4-scale, posix-durability with no rc=-9; decision BT-2 on the NFS/macOS diagnosis. |
| [K012](../k/K012.md) | NOTRUN on this host | none recorded | Live W58 exclusive-create and lost-reply recheck (coordinator); H9 exclusive create passed but the lost-reply recheck was not run. |
| [K013](../k/K013.md) | NOTRUN on this host | H2 k13-tickets cell (PASS on TCP, not run on RDMA); W88 and W137 tests. | Live abandoned-upload collection, RDMA and distinct-host acceptance. |
| [K014](../k/K014.md) | NOTRUN on this host | H2 k14-torn-read cell; the intel2 three-daemon gate (0 torn of 329,530 reads). | Orcd-mini and multi-host torn-read gate. |
| [K015](../k/K015.md) | NOTRUN on this host | Task N W52 20k, step-down 8k and lost-reply 2k runs; batch D cell H1. | Lost-reply mode on distinct hosts, a cold-remount read, the historical W52 A/B. Batch R passed W52 20k and step-down 8k on distinct hosts, TCP and RDMA, 12 of 12. Kill modes: K110. Blocks alpha. |
| [K016](../k/K016.md) | BUILD BLOCKED locally; acceptance NOTRUN | test_frag_record, test_store_durability, test_store_gc, tests/test_get_integrity.py; F4 fragment-integrity. | RDMA cells reading through the checked GET (decision BT-3) and the hardware gates on a fresh-format candidate. |
| [K017](../k/K017.md) | NOTRUN on this host | scripts/evidence/orcd-mini/orcd_mini_c1.sh 3600 WAIT_A WAIT_B on orcd-mini (70 min). | The coordinator's decision on the pub-stale criterion, and decision BT-4 on the unnamed gates. |
| [K018](../k/K018.md) | NOTRUN on this host | none recorded (H6 GC reclamation --posix passes on one host; the hardware gate has no named command) | The fold/GC hardware gate on distinct RDMA hosts (IOR cold verification, hardscan). |
| [K019](../k/K019.md) | NOTRUN on this host | test_reclaim, test_store_gc, test_meta_apply; F4 gc-reclamation --posix. | The final-drain and lost-ledger reconciliation gate on the alpha profile; decision BT-5. |
| [K020](../k/K020.md) | NOTRUN on this host | none recorded | Real-host capacity and protection-debt acceptance. |
| [K021](../k/K021.md) | NOTRUN on this host | none recorded (the original W119 gates have no named command; cells h12-posix-all-a and -b passed) | Rerun the original W119 RDMA, query and blocked-stop gates (the seven-client shape with query load); W65 beyond TCP. |
| [K022](../k/K022.md) | NOTRUN on this host | Batch S S2 (production caps, fcstor003-005, compactor parked 4 h, then rejoin); driver scripts/evidence/k22/k22_snapshot_import.sh; tests/test_k22_snapshot_import.py (H15, fixture fixed). | Snapshot-import bound at production caps; the H15 import rerun after the snapshot-import memory fix (the Nov 10 run never reached the import path); RDMA. |
| [K029](../k/K029.md) | NOTRUN on this host | not determined; seen on the shared intel2 K15 load; Task N 20k runs, step-down and lost-reply pairs and the batch S S1 soak did not reproduce it. | RDMA append qualification and sustained load (S1); no global performance acceptance. |
| [K033](../k/K033.md) | NOTRUN on this host | test_k33_payload.py, tests/test_k33_join_retry.py, cell a13-node-addition. | Addition under client load (H10, not run), cross-subnet (not coverable on the batch D hosts), RDMA and orcd-mini live gates; the fatal-read subfinding stays OPEN. |
| [K034](../k/K034.md) | NOTRUN on this host | tests/test_k34_stop_put.py, tests/test_k33_payload.py (20 of 20 PASS). | Live multi-host stop under load; b6-member-down cascade in cell rdma-4x1. |
| [K035](../k/K035.md) | NOTRUN on this host | test_k35_fsync_degraded.py. | Wider distinct-host and RDMA stripe-durability acceptance; the raw TCP FIN-counter limitation remains (Oct 29 follow-up). |
| [K036](../k/K036.md) | NOTRUN on this host | tests/test_k36_segment_recovery.py; crash-recovery tests in the K36 evidence. | Distinct-host recovery gate on the current profile (batch D ran single host); the fatal-read subfinding stays OPEN. Power loss is decided (D45: deferred with K23/W71), not owed. |
| [K037](../k/K037.md) | NOTRUN on this host | tests/test_k37_segment_rebuild.py, tests/test_k33_payload.py. | Distinct-host segment rebuild acceptance (multi-host, RDMA, orcd-mini). |
| [K038](../k/K038.md) | NOTRUN on this host | Two mounts, 4 writers, 4 KiB + fsync into one chunk (K122 review drivers, nuc): wave 91 code 0 EIO, devel 4 and 6 per set of 5 runs; earlier: node9900, 24 writers, one client, 0 EIO in 80 runs. | The orcd-mini ior hard rerun (O1) on a build that contains wave 91 (the user confirms a redeploy first), then the user's acceptance. |
| [K039](../k/K039.md) | NOTRUN on this host | tests/test_k35_fsync_degraded.py (cases 7 and 8) at the 10 s away-mark default. | Live multi-host stop, RDMA and orcd-mini checks; the K33 payload read EIO stays a separate item. |
| [K040](../k/K040.md) | NOTRUN on this host | tests/test_k38_shared_chunk_pressure.py --clients 2; tests/test_pub_unit_forward_abort.py. | Real-cluster and RDMA two-client shared-chunk acceptance, and a diagnosis of the orcd-mini O1 failure. |
| [K041](../k/K041.md) | NOTRUN on this host | test_k41_packer_placement.py, tests/test_k33_growth.py. | Live multi-host, RDMA and orcd-mini gates (the test-defect fix fd50deb31 is merged, wave 71). |
| [K042](../k/K042.md) | NOTRUN on this host | tests/test_k42_reap_owed.py (named on the fix page): private 4-member TCP cluster, reaper stopped, 20 of 20 clean stops failed before and pass after. | Only the rerun on the frozen candidate. Batch R (devel 60c9fcdad): the 4-member RDMA gate passed 3 of 3, 24 of 24 unmount revokes rc=0, longest 539 ms. |
| [K043](../k/K043.md) | NOTRUN on this host | test_pub_stage.c::test_reap_aborted_on_contact (fails on the base). tests/test_k43_coordinator_kill.py never failed on any build; the incident needed the soak's saturated apply. | The four-hour RDMA soak. Batch R: the coordinator-kill test passed 3 of 3 over RDMA (transport line changed by k43-rdma-variant.cmds) and 6 of 6 on TCP as shipped. |
| [K044](../k/K044.md) | NOTRUN on this host | a13-node-addition cell (seed down); seed sweeps and the 27-call management sweep. | Merged-candidate qualification and the cold-query cases (INCOMPLETE); H10 was not run. |
| [K048](../k/K048.md) | NOTRUN on this host | test_w130_dir_fault.py (W130 with a listing storm), tests/test_dir_migrate_visibility.py. | The W130 storm gate on the frozen candidate and the K74 ORCD live listing; the original incident stays unattributed. |
| [K049](../k/K049.md) | PASS, scoped alignment; real RDMA NOTRUN | rdma_handler_alignment in make asan-check (59/59), make tsan-check; UBSan negative and positive regression. | Integrated-candidate acceptance; which daemon entries upgraded to RDMA in the O8 run is not captured. |
| [K050](../k/K050.md) | NOTRUN on this host | Same-opid regression and the H8 dir-ops busy cell; deterministic four-member negative control. | Broader W159 latency and RDMA, multi-host and integrated acceptance. |
| [K102](../k/K102.md) | NOTRUN on this host | tests/test_k102_removed_inode_flush.py (4,992 retries and a refused stop after 62 s before, stop in 0.4 to 1.0 s after). | The clean stop on orcd-mini on the fixed candidate. |
| [K105](../k/K105.md) | NOTRUN on this host | tests/test_d4_progress.py (failed once in the wave 71 gate; 0 of 40 before and 0 of 80 after the fix). | A candidate-gone line observed in a run, or the next sighting explained; the wave 73 TSan-lane sighting on amd is still being checked against the inferred cause. |
| [K108](../k/K108.md) | NOTRUN on this host | Task EZ batch S2 method: a follower stalled 4 h then released on fcstor003-005 at production caps. | The S2 method with the RSS bound checked through drain, a production-scale recheck, a kill before the snapshot record, an audit of non-apply writers. |
| [K109](../k/K109.md) | PASS, scoped storage-fence test; S2 NOTRUN | Task EZ batch S2 method with one of three members alive but its apply stalled (6,832 clean unmounts failed); unit: tests/test_storage_fence_members.py. | The S2 method gate with clean unmounts during the stall at production caps; distinct hosts (the fix ran on xorinox with three private members on loopback). |
| [K112](../k/K112.md) | NOTRUN on this host | tests/test_append_cleanup.c (floor cases, fail on devel) and step 1 of tests/test_k42_peer_stop_open.py; live: tests/live/e2_peer_stop_loop.py on amd, 120 of 120 stops pass. | Only the candidate rerun: batch R passed 60 of 60 RDMA stops (longest revoke 245 ms). Revokes of 3.5 to 4.7 s under a live writer remain, not addressed. |
| [K113](../k/K113.md) | NOTRUN on this host | tests/test_k22_snapshot_import.py with the K109 fix present, on fstor007: failed 3 of 3 before (105 to 128 imports started, none applied), passes 3 of 3 after; every wave gate runs it. | The production snapshot window (512 MiB), distinct hosts and RDMA; whether a member converges when the leader keeps moving to newer images (a late ack for an older image is dropped); the FAIL state is row K119. |
| [K118](../k/K118.md) | PASS, scoped local test; full row VERIFY | tests/test_rebuild_local_authority.py (extracted code with stubs; fails on the parent commit). | A real run of a rebuild whose target leads the mark's group (only stubs ran); the length check answers INVAL on an export with a non-default chunk size until a client PUT sets the geometry. |

## Local executions

Every listed local command ran from the clone root with a 120 s deadline. The extracted tests used temporary compiler output and removed it. K016 did not reach its assertions.

- K004: `python3 tests/test_declaration_gate_handler.py` → PASS (rc 0); raw `/Users/mike/Documents/Codex/artifacts/verify-rows-20261113/k004-handler.log`, SHA-256 `c4d09694c0ec9cf7b06d5c49133029c221b9fec00b66a9ebb6d43158f24ae8b8`.
- K118: `python3 tests/test_rebuild_local_authority.py` → PASS (rc 0); raw `/Users/mike/Documents/Codex/artifacts/verify-rows-20261113/k118-local-authority.log`, SHA-256 `ee742132e69900decf170cc31f58b46514572de85972026e6a018bd8460e2345`.
- K005: `python3 scripts/reviews/k05_mtime_fence_capture.py` → PASS (rc 0); raw `/Users/mike/Documents/Codex/artifacts/verify-rows-20261113/k005-mtime-capture.log`, SHA-256 `62178e6d63f9df11bf320d356471ffc2d94462ce21b165a2e87f6ce8c4e7a415`. This exercises the captured mtime image, not the live session fence or partition gates.

### Additional bounded local checks

- K002: `python3 -c 'import sys; sys.path.insert(0,"tests"); import test_decoder_inputs; test_decoder_inputs.source_copy_regression()'` → PASS (rc 0), source-copy subcheck only; raw `/Users/mike/Documents/Codex/artifacts/verify-rows-20261113/k002-source-copy.log`, SHA-256 `76412ef9e9de1469c361a1f5ce608326f7532623c53988588205a60aa34a1b0b`.
- K049: `python3 tests/test_rdma_handler_alignment.py` → PASS (rc 0), extracted UBSan alignment check; raw `/Users/mike/Documents/Codex/artifacts/verify-rows-20261113/k049-alignment.log`, SHA-256 `a719ec48caab11159a58f03a50bf83eaaca007ac90806147c297f761313ccb0c`.
- K109: `python3 tests/test_storage_fence_members.py` → PASS (rc 0), extracted socketpair/majority check; raw `/Users/mike/Documents/Codex/artifacts/verify-rows-20261113/k109-storage-fence.log`, SHA-256 `ad1a0fe234614c7982bea11a686564a6f35752cf167711ecff5c71b0ed0fecf4`.
- K016: `python3 tests/test_get_integrity.py` → BUILD BLOCKED (rc 1), missing libefs.a; raw `/Users/mike/Documents/Codex/artifacts/verify-rows-20261113/k016-get-integrity.log`, SHA-256 `4775c8a208f203a0ed87ad0daaf9243c561fc69358e694fe2460db6cf2adbb94`.
- K016: `make -j2 libefs.a CC=clang` → BUILD BLOCKED (rc 2), Linux fopencookie and cookie_io_functions_t unavailable on macOS; raw `/Users/mike/Documents/Codex/artifacts/verify-rows-20261113/build-libefs.log`, SHA-256 `fdc8d13894c2a766dd633f56f89a352128c78f138376ab9be463a1f13f22eb27`.

### Local command disposition

- K001: stuck-worker, blocked-record and blocked-stderr tests require an `EFS_FAULTS` daemon, which cannot be built here (Linux `fopencookie` build failure). The orcd-mini stop gate also requires that host and a reserved run. The row does not give exact invocations.
- K002: `python3 tests/test_decoder_inputs.py` needs `tests/decoders/apply` and `check` binaries, absent here; `python3 tests/test_decoder_refusal.py` starts three real `efsd` daemons, absent here. `make decoder-check` requires a Linux gcc/libverbs sanitized build and its documented 1,200/7,200 s duration; no shortened variant was counted.
- K004: `./tests/test_declaration_gate` requires the full C library build blocked by Linux-only `fopencookie`; `c5-protocol-live` needs a private cluster matrix.
- K005: the live `scripts/evidence/k05/k05_session_fence_gate.sh` needs a reserved cluster, setup and cleanup arguments; the mtime capture ran locally. Partition and leader-change barriers are live gates.
- K006, K011–K015, K017–K022, K029: row reproducers are live loopback or distinct-host workloads, host-specific matrix cells, or missing exact commands. K017 explicitly requires a 70-minute orcd-mini run; K022 requires production caps and four-hour stall/rejoin.
- K016: `tests/test_get_integrity.py` was attempted and could not link without `libefs.a`; `make -j2 libefs.a CC=clang` failed on Linux-only `fopencookie` API. `test_frag_record`, `test_store_durability`, `test_store_gc` and F4 `fragment-integrity` need the same blocked library build or a live cluster.
- K019: `test_reclaim`, `test_store_gc` and `test_meta_apply` are C targets needing the blocked library build. The alpha-profile drain/ledger gate needs a Linux host and a defined fixture.
- K033: `tests/test_k33_join_retry.py` needs built `efsd` and `efs-mgmt`, then starts five private daemons; the binaries cannot be built here. `test_k33_payload.py` and A13 need FUSE/cluster.
- K034–K037, K039–K042, K050, K102, K105: named Python tests start private daemons and FUSE mounts; macOS has no `/dev/fuse` or `fusermount3`, and binaries are unavailable. Their distinct-host or frozen-candidate cells need a run window.
- K038: orcd-mini `ior hard` needs a user-confirmed wave-91 redeploy plus a reserved host; it is not a local script gate.
- K043: `tests/test_pub_stage` is a C target needing the blocked library build. `tests/test_k43_coordinator_kill.py` needs FUSE and six private daemons; the four-hour RDMA soak needs a distinct-host plan.
- K044, K048: A13, W130 storm and K74 listing are live cluster cells; exact standalone commands and fixtures are not specified in the rows. `tests/test_dir_migrate_visibility.py` extracts the production migration function but requires the blocked `libefs.a` link; it does not use FUSE.
- K049: alignment extracted test passed; `make asan-check` and `make tsan-check` require the Linux build plus sanitizer environment. The actual HCA upgrade identity remains unrecorded locally.
- K108: S2 uses a four-hour stalled follower at production caps, requiring the specified fcstor host window, private stores and RSS capture. No local equivalent qualifies it.
- K109: storage-fence extracted test passed; S2 clean-unmount during stalled apply requires a three-member production-cap cluster and FUSE.
- K112: `tests/test_append_cleanup` is a C target needing the blocked library build; `tests/live/e2_peer_stop_loop.py` starts FUSE clients on a private cluster. The frozen-candidate RDMA rerun is separate.
- K113: `tests/test_k22_snapshot_import.py` requires FUSE, efsd/efs-mgmt, a private cluster and the 512 MiB production window. The local binaries cannot be built.
- K118: extracted local-authority test passed; the real local-target rebuild needs a private cluster with a target that leads its mark group.

### Needs a host plan

- **Linux local/private:** efsd build with FUSE and `fusermount3`, private stores/ports, cleanup, bounded per-gate deadlines; covers the remaining local daemon/FUSE checks. A Linux gcc/libverbs toolchain is needed for decoder and sanitizer suites.
- **Distinct host TCP/RDMA:** reserve an actually idle eligible host and verify HCA transport, ownership, quotas, topology, and cleanup before H/c5/F4 and candidate matrix cells. No shared orcd-mini, fstor007, or node9900 resources were used in this audit.
- **Long production-profile gates:** K017 70-minute C1, K022/K108 four-hour snapshot stall, K043 four-hour RDMA soak, and K109 S2 clean unmount need explicit windows and evidence retention.
- **Frozen-candidate/user decision:** K038 requires confirmed wave-91 redeploy; K042/K112 need candidate reruns. Rows with unnamed gates or acceptance decisions need exact commands/criteria before a verdict.

## Limits and host plan

- Every scoped PASS remains narrower than row acceptance; the remaining gates are unqualified on this source commit. Some rows provide test names or cell labels but no complete invocation, fixture, expected check and cleanup command. Those are not executable acceptance recipes.
- Coordinate a genuinely idle, reserved host and exact fixture/cleanup plan for live gates. Use the frozen candidate where a row requires one. Shared hosts and orcd-mini were not touched. This macOS host cannot qualify Linux FUSE or real HCA/RDMA behavior.
- `make decoder-check` defaults to 1,200 seconds per target and 7,200 seconds for declaration/apply. It selects gcc and libverbs, unavailable on this host; no shortened run is counted as qualification.
- Historical results remain as linked in the K rows; this audit adds no claim about their raw evidence.
