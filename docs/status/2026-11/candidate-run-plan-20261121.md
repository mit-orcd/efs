# Candidate run plan without particular hosts (Task X6, Nov 21)

**Verdict: NOTRUN for the plan itself (nothing owed here ran on a frozen candidate); PASS for the three dry runs (3, 6 and 9 members start, mount, pass POSIX core, stop).** Planning page: no K row changes status because of it.

**Result:** the 42 VERIFY rows collapse into **16 runs** and **8 harnesses that were owed and are now built** (Task V1, [page](owed-harnesses-20261122.md)). The 16 runs take **about 31 hours** in sequence (1,884 minutes, estimates except where a batch page measured them) and **about 17 hours of wall time** on two hosts (node9900 TCP about 14 hours, fstor007 RDMA about 17 hours).

- **Purpose and gate:** make the Stage 1 VERIFY rows and the Stage 2 matrix runnable on any host, per the user's rule of Nov 21: "we dont need specific hosts available to reproduce / gate issues, the only exception is, whether a host supports rdma or not". Linked: [checklist section A](../archive/alpha-1.0-checklist-history.md#a-stage-2-freeze-a-reproducible-candidate-and-support-matrix), [D48](../decisions.md) (3, 6 and 9 members), [acceptance matrix](../archive/stage1-acceptance-matrix-20261030.md), [VERIFY-row audit](verify-row-audit-20261113.md).
- **Tested source:** devel `5a0ecccca` plus branch `claude/x6-candidate-run-plan-538e1a`: `6e120d58f` (matrix, test) and `03dc68690` (identity fix, runner), built `make -j8 all efsd` on node9900 from `git archive`, `EFS_GIT_ID=6e120d58ff83…`, gcc 11.5.0. The dry runs used `6e120d58f` with the `scripts/qualify.py`, matrix and test files of `03dc68690` copied over it.
- **Environment:** node9900 (192 CPUs, RHEL 9, Python 3.9.25, libfuse read from `/data1/efs/deps/libfuse`), TCP loopback, direct fragment I/O (the only mode), stores and mounts under `/tmp/efs-x6-w<N>`, `TMPDIR=/tmp/efs-x6-tmp/t<N>`. Load average 17 to 20 during the runs (a wave gate and other sessions were running). `ibv_devices` shows `mlx5_0` on node9900, but the brief calls it TCP only and no RDMA run was made.

## What changed in the matrix

`scripts/qualify_matrix.json` no longer names a host. Removed: `nuc-private-3`, `orcd-mini-rdma`, `intel-4x2-tcp`, `bare-metal-3-tcp`, `bare-metal-4-tcp`, `bare-metal-5-tcp`, and the host allow-list (now empty, with the rule recorded). Kept: `loopback-3`, `loopback-4` (D43 expiry fixture), `loopback-5` (F4 gc/fragment gates). Added: `loopback-6` and `loopback-9`. The cells are `3-member`, `6-member`, `9-member` and `once`; the items point at them.

A topology is a property set: N members on one host, private ports, stores and mounts under `--work DIR`. TCP runs on any host; add `--rdma-dev HCA` on a host that has one and the daemons, mounts and live harnesses use RDMA (k13, fragment-integrity and d5-expiry stay TCP). The reader is `scripts/qualify.py` (`plan --check` passes; `tests/test_qualify_driver.py` passes on node9900, it reads `/proc` and cannot run on the Mac). `loopback-6` and `loopback-9` skip the live harnesses and the soak: those start their own private clusters, so the member count does not change them and they run once, in `loopback-3`.

Port windows (`--private-port-base` to the A13 cluster) are disjoint for 3, 5, 6 and 9: 18900, 19600, 19200 and 19900. Pass `--port-base/--private-port-base` to place a run beside others.

Also fixed in `scripts/qualify.py`: in loopback mode the identity gate read the mounts' control endpoint under the caller's `TMPDIR`, while the mounts keep it under `<work>/tmp` (K145). Every loopback `identity` gate was NOTRUN ("identity unreadable"). It now reads under the mounts' `TMPDIR`; a test covers it.

## The runs

Commands use `SRC` (candidate tree), `FAULTS` (a second tree built with `make EFS_FAULTS=1 efsd efs-fuse efs-mgmt`), `SHA` (the frozen commit) and `DIR` (an empty directory). RDMA runs need a host with an HCA, today fstor007: add `--rdma-dev mlx5_0`, or `RDMA_DEV=mlx5_0 RDMA_IP=<its IPv4>` for the own-run batch. "Pass" means every gate or command exits 0 and the run's own checks hold.

| Run | Property | Command | Time | Pass condition |
| --- | --- | --- | ---: | --- |
| CT3 | 3 members, TCP | `python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-3 --candidate SHA --work DIR/w --out DIR/o` | 26 min (measured on a withdrawn 8-CPU host) | every gate PASS except `topology` (see finding 1); includes append-failover, k14, k13, fragment-integrity, gc-reclamation, ao-readdir, d5-expiry and the 15-minute soak rehearsal |
| CT6, CT9 | 6, 9 members, TCP | same with `--topology loopback-6` / `loopback-9` | 60, 90 min (estimate) | same, size-dependent gates only |
| CR3, CR6, CR9 | 3, 6, 9 members, RDMA | the CT command plus `--rdma-dev mlx5_0` on fstor007 | 26, 60, 90 min | same; the RDMA-up lines are in the daemon logs |
| OT | 3 members (6 for K43), TCP, own runs | `scripts/evidence/x6/own_runs.sh SRC FAULTS DIR/ot tcp` | 65 min (batch D wall times) plus about 7 min for H-a to H-f | every line of `results.tsv` has rc 0 (append, k14/k13/fragment, w130, member-down family, recovery, gc, namespace, k05 fence, clean-stop and the five owed harnesses) |
| OR | same, RDMA | `RDMA_DEV=mlx5_0 RDMA_IP=… scripts/evidence/x6/own_runs.sh SRC FAULTS DIR/or rdma` | 74 min | same; includes 3 x 20 clean stops (K42, K112) |
| SCt, SCr | 3 members, 2 mounts, TCP / RDMA | `python3 tests/test_k38_shared_chunk_pressure.py --clients 2` at least 10 times, `EFS_TRANSPORT` set | 10 min each | 0 EIO, no torn read |
| DC | decoder gates | `make decoder-check` | 120 min | 26 of 26 targets rc 0 |
| SR | sanitizers, RDMA host | `tests/sanitizer_check.sh asan` then `tsan`, `EFS_RDMA_DEV=mlx5_0` | 18 min | 0 failed; log shows RDMA entries |
| E3 | 3 and 5 members | `python3 tests/test_e3_catchup.py 3` and `5` | 5 min | PASS, 0 mismatches |
| SIt, SIr | 3 members, stalled follower, production caps | `scripts/evidence/task-ey/controller/h/tcp-h15.cmds` through `run_cmds.sh`, TCP / RDMA | up to 8 h each (batch D deadline 28,800 s) | RSS within bound through drain; every clean unmount rc 0 during the stall |
| SKr | 5 to 7 members, RDMA, 4 h | `python3 scripts/soak.py --work DIR/s --out DIR/so --hours 4 --profile endurance --source SHA`, `EFS_TRANSPORT=rdma` | 4.5 h | every acknowledged version and append reads back exact; no writer error |
| H-a | K12, 3 members, TCP or RDMA | `cd FAULTS && python3 scripts/evidence/k12/create_lost_reply.py --work DIR/w` | 6 s | `VERDICT K12 PASS`: 5 lost-reply O_EXCL creates, no EEXIST, cold read exact |
| H-b | K5, 3 members, SIGSTOP or netns partition | `cd FAULTS && python3 scripts/evidence/k05/partition_client.py --work DIR/w [--partition netns]` | 7 s (netns 6 s) | two `VERDICT K5 PASS` lines (partition, leader-change) |
| H-c | K21, 7 clients, TCP or RDMA | `cd FAULTS && python3 scripts/evidence/k21/seven_clients.py --work DIR/w` | 1 min | `K21-suites` and `K21-stop` PASS (7 suites rc 0, 7 clean stops); the flock tests failed in 6 of 11 dry runs (finding 5) |
| H-d | K33, K44, 3 to 4 members | `cd FAULTS && python3 scripts/evidence/k33/addition_under_load.py --work DIR/w` | 70 s | `VERDICT K33 PASS` and `VERDICT K44 PASS` |
| H-e | K118, 3 members | `cd FAULTS && python3 scripts/evidence/k118/local_rebuild.py --work DIR/w` | 10 s | `VERDICT K118 PASS`: node 3 leads both groups and rebuilds its own fragments |
| H-f | K1, K102 | `scripts/evidence/x6/run_cmds.sh SRC FAULTS DIR/cs cs tcp scripts/evidence/x6/clean-stop.cmds` | 3 min | 12 of 12 rc 0 |
| H-g | K17, 3 members, 2 mounts | `cd FAULTS && python3 scripts/evidence/k17/c1_one_host.py --work DIR/w --seconds 3600` | 62 min (150 s dry run took 2 min 44 s) | `VERDICT K17 PASS`; pub-stale count printed, criterion still the coordinator's |
| H-h | K18, K38 ior hard | `cd FAULTS && python3 scripts/evidence/k18/ior_hard.py --work DIR/w` (K38: `--cases 8:2 --no-restart-scan`) | see page | `VERDICT K18 PASS` for 4 ranks on 1 mount and 36 ranks on 9; `VERDICT K38 PASS` |

Harnesses H-a to H-h were owed (no host-free command existed) and are built by Task V1: scripts, dry runs on node9900 and what each does not prove are on [owed-harnesses-20261122.md](owed-harnesses-20261122.md). H-a to H-e are in the own-run batch through `scripts/evidence/x6/owed-harnesses.cmds`, H-f through `scripts/evidence/x6/clean-stop.cmds` (TCP only); H-g and H-h are long and run by hand.

## Where distinct hosts were essential

Most were not. Batch D's own runs H1 to H15 ran on one host (`run_h.sh` on fcstor012, [batch D](batch-d-distinct-host-20261109.md), Limitations); only the cells, H7, H9 and H12 used distinct member hosts. Batch R's K110, K112 and K43 runs were one-host loopback as well. A row below is marked "no" when its proof is a process kill, stop, stall or fault injection, which one host reproduces exactly.

- **K5, the partitioned client (partly essential).** A real partition drops packets while both sides run. One-host equivalents: SIGSTOP the client (sockets stay open, no FIN, leases expire) or a user-and-network namespace with a dropped veth (needs `unshare -rn`, untested here). They prove the lease-expiry and fence logic. They do not prove NIC or switch behaviour, TCP retransmission timing across a real link, or RDMA queue-pair error handling.
- **K35, a silent host (partly essential).** `kill -9` of a daemon makes the kernel send FIN or RST; a dead machine sends nothing (the "raw TCP FIN-counter limitation" of the row). SIGSTOP of a member leaves its connections open and silent, which is the closest form. It does not prove how a peer's TCP stack times out a host that vanished.
- **K20, per-disk free space (partly essential).** One host with one filesystem proves quota-bounded capacity and protection-debt arithmetic at 3, 6 and 9 members. It cannot show members reporting different free space from different disks; separate filesystems need root (loop or tmpfs mounts).
- **K33, cross-subnet (essential).** Address discovery across two subnets needs two subnets; loopback aliases share one. No one-host equivalent: drop it by decision or leave it NOTRUN.
- **K36, power loss.** Needs a machine power cycle. D45 defers it; `kill -9` covers the unclean process stop only.
- **K49, RDMA (the one real host property).** Needs an HCA, as the user's rule says.

## Dry runs (3, 6 and 9 members, TCP, node9900)

Command, per size N (`identity,topology,posix-core` only; the long gates did not run because the candidate is not frozen):

```bash
python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-N \
  --candidate 6e120d58ff83874475f12b3bc6be3f1ecb40972e --work /tmp/efs-x6-wN --out /tmp/efs-x6-outN \
  --gates identity,topology,posix-core
```

| Members | identity | topology | posix-core | Wall | Left behind |
| --- | --- | --- | --- | --- | --- |
| 3 | PASS | NOTRUN (finding 1) | PASS 218 of 218 cases | 18.4 s | no process, mount or work directory |
| 6 | PASS | NOTRUN | PASS 218 of 218 | 18.6 s | none |
| 9 | PASS | NOTRUN | PASS 218 of 218 | 17.9 s | none |

Each run formed the cluster, mounted both clients, ran the 218 POSIX cases (writes, fsync, rename, unlink) and stopped. Logs and the draft summaries are in `~/erbmi1/efs-artifacts/x6-run-plan-20261121/` on node9900 (user erbmi1) (shared home, outside Git): `dry-3.log`, `dry-6.log`, `dry-9.log`, `out3`, `out6`, `out9`, `SHA256SUMS` (sha256 `135c1c72c105f4c72d4b0859b0ea94bf4f74e2465c02c7d0e3ea0f89c5d663c1`). A first attempt, before the identity fix, ended with `identity` NOTRUN and is not kept.


## Per-row table

Run ids are defined above. "Distinct hosts essential" asks whether the row's proof needs separate machines, or only happened to run on them.

| Row | Runs | Distinct hosts essential? |
| --- | --- | --- |
| [K1](../k/K001.md) | H-f | No |
| [K2](../k/K002.md) | DC, CT3/6/9, CR3/6/9 | No |
| [K4](../k/K004.md) | CT3/6/9, CR3/6/9 | No |
| [K5](../k/K005.md) | OT, OR, H-b | Partly: a partition |
| [K6](../k/K006.md) | OT, OR | No |
| [K11](../k/K011.md) | CT3/6/9, CR3/6/9 | No |
| [K12](../k/K012.md) | H-a | No |
| [K13](../k/K013.md) | OT, CT3 | No |
| [K14](../k/K014.md) | OT, OR | No |
| [K15](../k/K015.md) | OT, OR, SKr | No |
| [K16](../k/K016.md) | CR3/6/9, OT | No |
| [K17](../k/K017.md) | H-g | No |
| [K18](../k/K018.md) | H-h | No |
| [K19](../k/K019.md) | OT, CT3 | No |
| [K20](../k/K020.md) | CT3/6/9, CR3/6/9 | Partly: per-disk free space |
| [K21](../k/K021.md) | H-c | No |
| [K22](../k/K022.md) | SIt, SIr | No |
| [K29](../k/K029.md) | OT, OR, SKr | No |
| [K33](../k/K033.md) | CT3/6/9, CR3/6/9, H-d | Cross-subnet: yes |
| [K34](../k/K034.md) | OT, OR, CT/CR | No |
| [K35](../k/K035.md) | OT, OR | Partly: a silent host |
| [K36](../k/K036.md) | OT, OR | No |
| [K37](../k/K037.md) | OT, OR | No |
| [K38](../k/K038.md) | SCt, SCr, H-h | No |
| [K39](../k/K039.md) | OT, OR | No |
| [K40](../k/K040.md) | SCt, SCr | No |
| [K41](../k/K041.md) | OT, OR | No |
| [K42](../k/K042.md) | OR, CR3/6/9 | No |
| [K43](../k/K043.md) | OT, OR, SKr | No |
| [K44](../k/K044.md) | CT3/6/9, CR3/6/9, H-d | No |
| [K48](../k/K048.md) | OT, OR | No |
| [K49](../k/K049.md) | SR | RDMA only: needs an HCA |
| [K50](../k/K050.md) | OT, OR | No |
| [K102](../k/K102.md) | H-f | No |
| [K105](../k/K105.md) | all runs | No |
| [K108](../k/K108.md) | SIt, SIr | No |
| [K109](../k/K109.md) | SIt | No |
| [K112](../k/K112.md) | OR, OT | No |
| [K113](../k/K113.md) | SIt, SIr | No |
| [K118](../k/K118.md) | H-e | No |
| [K144](../k/K144.md) | E3, CT3 | No |
| [K146](../k/K146.md) | OT | No |

## Owed lines to rewrite

For the coordinator to apply to the K row files (not edited here). Old text is the row's current Owed line; proposed text is at most 200 characters.

- **K1**
  - Old: Retained orcd-mini `stop.sh` and blocked-handler qualification (coordinator); nuc stop evidence is summary-only.
  - Proposed (169): Clean stop on one host: x6/clean-stop.cmds (stuck worker, blocked handler, blocked stderr, removed-inode flush) 3 of 3 each on TCP (H-f, OT); same stop path on any host.
- **K2**
  - Old: `c5-protocol-live` tag refusals in every cell and decision BT-1; F5 ran 26/26 on the candidate with gcc only (fstor007 has no clang).
  - Proposed (172): F5 `make decoder-check` (gcc; no clang on either host) plus c5-protocol-live tag refusals in every cell CT3, CT6, CT9, CR3, CR6, CR9; decision BT-1 stays the coordinator's.
- **K4**
  - Old: `c5-protocol-live` `wire` refusals (undeclared, older, bad-magic) on every member of every cell.
  - Proposed (139): c5-protocol-live `wire` refusals (undeclared, older, bad-magic) pass on every member in cells CT3, CT6, CT9 (TCP) and CR3, CR6, CR9 (RDMA).
- **K5**
  - Old: Partitioned-client and leader-change barrier gates (W72, not run in batch D); fresh raw fence qualification (H14 2/2 PASS on TCP and RDMA Nov 10, RDMA transport not in kept logs).
  - Proposed (183): k05 fence gate 2/2 on TCP and RDMA (OT, OR). Partitioned client and leader-change barrier: k05/partition_client.py, SIGSTOP and netns packet drop (H-b); a physical link is not proven.
- **K6**
  - Old: Distinct-host and RDMA decoder qualification; H3 not run on RDMA.
  - Proposed (123): W130 dir fault (tests/test_w130_dir_fault.py) 3/3 on TCP (OT) and on RDMA (OR); the RDMA pass is new, batch D never ran it.
- **K11**
  - Old: Cells `e1-manifest`, `e4-scale`, `posix-durability` with no rc=-9; decision BT-2 on the NFS/macOS diagnosis.
  - Proposed (163): Cells e1-manifest, e4-scale, posix-durability pass with no `fetch published .* rc=-9` in any client log, in CT3, CT6, CT9 and CR3, CR6, CR9. BT-2 stays a decision.
- **K12**
  - Old: Live W58 exclusive-create and lost-reply recheck (coordinator); H9 exclusive create passed but the lost-reply recheck was not run.
  - Proposed (191): Lost-reply O_EXCL create: scripts/evidence/k12/create_lost_reply.py (H-a, EFS_FAULTS client, 5 creates, no EEXIST, cold read exact); posix-core in the cells covers the plain exclusive create.
- **K13**
  - Old: Live abandoned-upload collection, RDMA and distinct-host acceptance.
  - Proposed (175): k13-tickets pass in OT (TCP only: the harness has no RDMA mode, so the RDMA part is a harness gap, not NOTRUN on a host); abandoned-upload collection on kill -9 of the client.
- **K14**
  - Old: Orcd-mini and multi-host torn-read gate.
  - Proposed (142): k14-torn-read phases 1-7 with the EFS_FAULTS tree pass on TCP (OT) and RDMA (OR) on one host; distinct hosts add nothing the harness measures.
- **K15**
  - Old: Lost-reply mode on distinct hosts, a cold-remount read, the historical W52 A/B. Batch R passed W52 20k and step-down 8k on distinct hosts, TCP and RDMA, 12 of 12. Kill modes: K110. Blocks alpha.
  - Proposed (180): Own-run append batch tcp-h01 and rdma-h01 (W52 20k, step-down 8k, lost-reply 2k) pass 12 of 12 on one host; cold-remount read and W52 A/B are separate (A/B baseline predates W153).
- **K16**
  - Old: RDMA cells reading through the checked GET (decision BT-3) and the hardware gates on a fresh-format candidate.
  - Proposed (136): RDMA cells CR3, CR6, CR9 read through the checked GET; fragment-integrity passes in OT (TCP only); fresh format on the frozen candidate.
- **K17**
  - Old: The coordinator's decision on the `pub-stale` criterion, and decision BT-4 on the unnamed gates.
  - Proposed (199): Decide the pub-stale criterion (coordinator). Then k17/c1_one_host.py --seconds 3600 (H-g, 3 members, 2 mounts): errors 0, cross-check rc 0, no publish-stalled or flush-meta; pub-stale count printed.
- **K18**
  - Old: The fold/GC hardware gate on distinct RDMA hosts (IOR cold verification, hardscan).
  - Proposed (188): Fold/GC gate: k18/ior_hard.py (H-h) with ior from the shared ORCD home: 4 ranks on 1 mount and 36 on 9, cold verify, restart, hardscan bad=0 short=0, unlink reclaimed. One host, no fabric.
- **K19**
  - Old: The final-drain and lost-ledger reconciliation gate on the alpha profile; decision BT-5.
  - Proposed (168): gc-reclamation (--posix and --put-barrier-fault) passes in OT and in CT3's live gates; final-drain and lost-ledger reconciliation on the alpha profile is decision BT-5.
- **K20**
  - Old: Real-host capacity and protection-debt acceptance.
  - Proposed (170): b-checks pass at 3, 6 and 9 members on a quiet host (quota-bounded capacity and protection debt). Per-device free space of separate disks is not proven on one filesystem.
- **K21**
  - Old: Rerun the original W119 RDMA, query and blocked-stop gates (the seven-client shape with query load); W65 beyond TCP.
  - Proposed (181): W119 shape: k21/seven_clients.py (H-c): 7 clients --suite all with query load, then 7 concurrent clean stops, TCP or RDMA. The flock tests failed in 6 of 11 dry runs (finding 5).
- **K22**
  - Old: Snapshot-import bound at production caps; the H15 import rerun after the snapshot-import memory fix (the Nov 10 run never reached the import path); RDMA.
  - Proposed (175): Snapshot import at production caps, ring fixture (k22_snapshot_import.sh, tcp-h15.cmds) passes on TCP (SIt) and RDMA (SIr): RSS bound held through drain, leader admission 3/3.
- **K29**
  - Old: RDMA append qualification and sustained load (S1); no global performance acceptance.
  - Proposed (150): Append gates in OT and OR pass; 4-hour endurance soak over RDMA (SKr) shows no append stall near zero (no leader change); no global performance claim.
- **K33**
  - Old: Addition under client load (H10, not run), cross-subnet (not coverable on the batch D hosts), RDMA and orcd-mini live gates; the fatal-read subfinding stays OPEN.
  - Proposed (194): a13-node-addition passes in every cell; addition under client load: k33/addition_under_load.py (H-d, no load error, 20+ acked files across the move). Cross-subnet cannot run on one host: decide.
- **K34**
  - Old: Live multi-host stop under load; `b6-member-down` cascade in cell `rdma-4x1`.
  - Proposed (133): tests/test_k33_payload.py x20 and the loaded clean-stop loop pass in OT and OR; b6-member-down cascade passes in CT3/6/9 and CR3/6/9.
- **K35**
  - Old: Wider distinct-host and RDMA stripe-durability acceptance; the raw TCP FIN-counter limitation remains (Oct 29 follow-up).
  - Proposed (177): test_k35_fsync_degraded.py passes in OT and OR. kill -9 sends FIN/RST; a dead host does not: SIGSTOP of a member is the closest one-host form, a real silent host stays unproven.
- **K36**
  - Old: Distinct-host recovery gate on the current profile (batch D ran single host); the fatal-read subfinding stays OPEN. Power loss is decided (D45: deferred with K23/W71), not owed.
  - Proposed (163): test_k36_recovery and test_k36_segment_recovery 3 of 3 each on TCP (OT) and RDMA (OR); kill -9 is the unclean stop. Machine power loss is deferred (D45), not owed.
- **K37**
  - Old: Distinct-host segment rebuild acceptance (multi-host, RDMA, orcd-mini).
  - Proposed (96): test_k37_segment_rebuild 3 of 3 on TCP (OT) and RDMA (OR), one host, members on separate stores.
- **K38**
  - Old: The orcd-mini `ior hard` rerun (O1) on a build that contains wave 91 (the user confirms a redeploy first), then the user's acceptance.
  - Proposed (192): tests/test_k38_shared_chunk_pressure.py --clients 2, 10 runs per transport, no EIO; ior hard rerun: k18/ior_hard.py --cases 8:2 --no-restart-scan (H-h, 2 mounts). User's acceptance still owed.
- **K39**
  - Old: Live multi-host stop, RDMA and orcd-mini checks; the K33 payload read EIO stays a separate item.
  - Proposed (159): test_k35_fsync_degraded.py cases 7 and 8 at the 10 s default pass in OT and OR (member stopped with one down of four); the K33 payload read EIO stays separate.
- **K40**
  - Old: Real-cluster and RDMA two-client shared-chunk acceptance, and a diagnosis of the orcd-mini O1 failure.
  - Proposed (146): Two-mount shared-chunk pressure test (--clients 2) passes at least 10 runs on TCP (SCt) and RDMA (SCr), no EIO; the O1 failure diagnosis is K38's.
- **K41**
  - Old: Live multi-host, RDMA and orcd-mini gates (the test-defect fix `fd50deb31` is merged, wave 71).
  - Proposed (148): test_k41_packer_placement x10 and test_k33_growth x10 pass in OT and OR on one host; the packer never writes a segment degraded to a stopped member.
- **K42**
  - Old: Only the rerun on the frozen candidate. Batch R (devel `60c9fcdad`): the 4-member RDMA gate passed 3 of 3, 24 of 24 unmount revokes `rc=0`, longest 539 ms.
  - Proposed (126): e2-peer-stop-loop 3 x 20 clean stops on RDMA (OR rdma-k42-e2) and the cells' e2-client-stop pass; frozen-candidate rerun only.
- **K43**
  - Old: The four-hour RDMA soak. Batch R: the coordinator-kill test passed 3 of 3 over RDMA (transport line changed by `k43-rdma-variant.cmds`) and 6 of 6 on TCP as shipped.
  - Proposed (147): Coordinator-kill test 3 of 3 on TCP (OT); RDMA variant needs the one-line transport edit; 4-hour RDMA soak with the kill schedule (SKr) ends clean.
- **K44**
  - Old: Merged-candidate qualification and the cold-query cases (INCOMPLETE); H10 was not run.
  - Proposed (199): a13-node-addition (seed down) passes in every cell; k33/addition_under_load.py (H-d): retired seed answers mkfs/policy/resync, seed stopped, cold mount via node 4 exact, cold query counts every file.
- **K48**
  - Old: The W130 storm gate on the frozen candidate and the K74 ORCD live listing; the original incident stays unattributed.
  - Proposed (163): W130 listing storm (test_w130_dir_fault.py) 3 of 3 on TCP and RDMA, plus ao-readdir-live (tests/test_ao_readdir_live.py) in OT and OR; incident stays unattributed.
- **K49**
  - Old: Integrated-candidate acceptance; which daemon entries upgraded to RDMA in the O8 run is not captured.
  - Proposed (131): tests/sanitizer_check.sh asan and tsan on fstor007 with EFS_RDMA_DEV set; keep the log lines showing which daemon entries ran RDMA.
- **K50**
  - Old: Broader W159 latency and RDMA, multi-host and integrated acceptance.
  - Proposed (140): dir-ops-busy x3, dir-ops-core and ao-readdir-live pass on TCP (OT) and RDMA (OR rdma-dirops); latency numbers from the run, no global claim.
- **K102**
  - Old: The clean stop on orcd-mini on the fixed candidate.
  - Proposed (177): Clean stop with a failed write of a removed inode: tests/test_k102_removed_inode_flush.py 3 of 3 (x6/clean-stop.cmds, H-f) plus e2-client-stop in the cells; no orcd-mini needed.
- **K105**
  - Old: A `candidate-gone` line observed in a run, or the next sighting explained; the wave 73 TSan-lane sighting on amd is still being checked against the inferred cause.
  - Proposed (148): Scan the logs of every run above for `candidate-gone`; a sighting must be explained; none seen across the 16 runs closes the row. No run of its own.
- **K108**
  - Old: The S2 method with the RSS bound checked through drain, a production-scale recheck, a kill before the snapshot record, an audit of non-apply writers.
  - Proposed (164): Snapshot import RSS stays within the bound through drain on TCP and RDMA (SIt, SIr); a kill before the snapshot record and the non-apply writer audit stay separate.
- **K109**
  - Old: The S2 method gate with clean unmounts during the stall at production caps; distinct hosts (the fix ran on xorinox with three private members on loopback).
  - Proposed (155): SIt with clean unmounts during the stall (SIGSTOP member, production caps): every unmount rc 0; the fix was already shown on one host with private members.
- **K112**
  - Old: Only the candidate rerun: batch R passed 60 of 60 RDMA stops (longest revoke 245 ms). Revokes of 3.5 to 4.7 s under a live writer remain, not addressed.
  - Proposed (154): e2-peer-stop-loop 3 x 20 stops on RDMA (OR) and 20 on TCP (OT) pass, no `append-open-by-other-session` or `uncertified-busy`; frozen-candidate rerun only.
- **K113**
  - Old: The production snapshot window (512 MiB), distinct hosts and RDMA; whether a member converges when the leader keeps moving to newer images (a late ack for an older image is dropped); the FAIL state is row K119.
  - Proposed (150): Snapshot rejoin under sustained load at the 512 MiB production window on TCP and RDMA converges while the leader keeps moving; the FAIL state is K119.
- **K118**
  - Old: A real run of a rebuild whose target leads the mark's group (only stubs ran); the length check answers INVAL on an export with a non-default chunk size until a client PUT sets the geometry.
  - Proposed (173): Rebuild whose target leads the mark's group on a real cluster: k118/local_rebuild.py (H-e, 3 members, node 3 leads both groups); the INVAL on a non-default chunk size stays.
- **K144**
  - Old: Candidate runs: `tests/test_e3_catchup.py` at 3 and 5 members with the mismatch diagnostic, 0 mismatches; a mismatch reopens the row.
  - Proposed (169): `python3 tests/test_e3_catchup.py 3` and `... 5` on the frozen candidate: 0 mismatches with the diagnostic on, plus the cells' e3-turnover; one mismatch reopens the row.
- **K146**
  - Old: Candidate runs: a fresh-tree K5 fence gate with logs kept, `flock_unlock_on_close` passing; one failure reopens the row.
  - Proposed (121): k05 fence gate (tcp-h14b.cmds) on a fresh tree with logs kept: flock_unlock_on_close passes; one failure reopens the row.

## Findings for the coordinator

1. **The `topology` gate returns NOTRUN for any single-host cluster** ("not distinct failure domains (A4)"), so no cell of this matrix can reach PASS overall. That follows checklist A4 as written; it contradicts the user's Nov 21 rule. Decision needed: reword A4 (distinct hosts are not required) and change `g_topology` to report the shape as a property, or accept NOTRUN. Not changed here.
2. `make test` on devel `5a0ecccca` fails to compile `tests/test_k136_create_capture.py` (`create_file_batch` too few arguments) on node9900, gcc 11.5. Not touched by this branch.
3. Gaps the plan exposes: k13-tickets, fragment-integrity and d5-expiry have no RDMA mode; `scripts/evidence/dw/k38_dw_campaign.py` hardcodes fcstor hosts (replaced here by the one-host pressure test); the batch D `.cmds` files carry that campaign's HCA and address (the runner maps them through `RDMA_DEV` and `RDMA_IP`); the `tcp-h03` (w130) lines run under RDMA through the environment only, which batch D never tried.
4. Estimates for CT6, CT9 and SKr are not measured. CT3's 26 minutes was measured on a withdrawn 8-CPU host.

5. Task V1 dry runs ([page](owed-harnesses-20261122.md#findings)): H-c found `flock_unlock_on_close` and `flock_second_fd_exclusive` failing in 6 of 11 runs (`release-flock: resource busy`), which K146 says reopens the row; and `ior` exists in the shared ORCD home (`$HOME/orcd/scratch/efs-io500/io500/bin/ior`), so H-h needed no install.

## Limitations and remaining gates

No candidate is frozen, so none of the 16 runs ran. The dry runs prove startup, mount, a POSIX write load and a clean stop at three sizes on TCP only; RDMA was not run. The eight harnesses are built and dry-run (Task V1); none has run on a frozen candidate, so the rows that name them stay VERIFY.

## Reproduction

1. Build the candidate on a Linux host (`make -j16 all efsd`, `EFS_GIT_ID=<sha>`), plus a `EFS_FAULTS=1` tree for the own-run batch.
2. The own-run batch is `scripts/evidence/x6/own_runs.sh`; it calls `scripts/evidence/x6/run_cmds.sh` on the batch D command files and on `scripts/evidence/x6/rdma-dirops.cmds` (the dir-ops lines without a fixed transport). Run the commands in the table above, one screen per run with `SCREENDIR=$HOME/.screen`; raw output goes outside Git (`~/efs-artifacts/`).
3. Check: `python3 scripts/qualify.py plan --check` and `python3 tests/test_qualify_driver.py` (Linux).
4. Clean up: the driver deletes its `--work` tree; remove `DIR` with `edelete --force --delete`; stop leftovers by exact pid.

