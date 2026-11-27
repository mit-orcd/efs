# Candidate run plan at devel `f6704c81d` (Task S5, Nov 24)

**Verdict: NOTRUN for the plan itself (no candidate is frozen; no run owed here ran). The mechanical checks that need no long run PASS: every named script exists, every gate cited is one of the 25 in the matrix, and every cited test is in the `make test` or `make test-long` recipe except the ones listed under "Gaps".** Planning page: no K row, checklist mark or ledger row changes because of it. It replaces the row-to-run mapping of the [Nov 21 plan](candidate-run-plan-20261121.md), which stays as history.

**Result:** the **132 rows** that are VERIFY (53) or FIXED (79) at devel `f6704c81d` are covered by **18 run entries** (table below; Q is six cells, OT, OR, SC and SI two each). By tier: **56 rows have a row-specific live command** (a qualify gate, an own-run line, an evidence script or a live test), **75 have a named test in the recipe only** (they ride on `make test-all`), and **1 has no command that asserts its fix** (K092, listed under "Gaps"). So **131 of 132 rows are covered by a command (56 with a live one, 75 with a named test) and 1 is not**. The tier counts were checked against the `make -n test-all` recipe tokens (a Python test by its path, a C test by its `./tests/<binary>`). The rows are also listed by run, in "Runs by row group" below.

- **Purpose and gate:** the Stage 1 acceptance runs (every VERIFY and FIXED row owes a run on the frozen candidate) and the Stage 2 matrix share one candidate, so the plan says which few runs cover the rows. Linked: [Stage 2 run map](stage2-run-map-20261122.md) (38 items, 11 h on two hosts), [checklist](../alpha-1.0-2plus1-checklist.md), the K rows under `docs/status/k/`, [documents page](stage2-documents-20261124.md).
- **Tested source:** devel `f6704c81d` (branch `claude/s5-stage2-docs-5c7848`, no product change). The Mac checks ran in this worktree; node9900 received one gzipped `git archive` of this commit under `/tmp/efs-s5-a` for the host-side checks of the [documents page](stage2-documents-20261124.md).
- **Environment of the checks on this page:** macOS (the Mac cannot build EFS); no run on a cluster; node9900 reached through `.claude/coord-scripts/orcd`.
- **What changed since Nov 21:** the register went from 42 VERIFY rows to 53 VERIFY and 79 FIXED (168 rows). New since Nov 21 (the rows the Nov 21 table did not map): VERIFY K106, K111, K153, K156, K157, K159, K161, K163, K164, K166, K168 and FIXED K160, K162, plus the FIXED rows whose Owed lines name live runs. Five rows are OPEN (K134, K150, K158, K165, K167) and six DECIDED; none of them is owed a run here.

## Mechanical checks (Mac, this worktree)

| Check | Result |
| --- | --- |
| `python3 scripts/qualify.py plan --matrix scripts/qualify_matrix.json --check` | `26 items, 5 topologies OK`; 25 gates in `loopback-3` |
| every `tests/` and `scripts/` path named by a VERIFY or FIXED row file | 131 distinct paths; the only misses are two names cut short by my pattern (`k43-rdma-variant.cmds`, `k110-settled-tcp.cmds`; both exist) |
| every path of the Nov 21 plan and the run map | all exist; the command files `scripts/evidence/x6/own_runs.sh` reads all exist; `rdma-h15.cmds` does not, and is not needed (see SI) |
| named tests against `make -n test` and `make -n test-long` | 91 tests named by rows: 34 in `make test`, 52 in `make test-long`, 3 run by a gate or live harness (`tests/live/append_failover.py`, `tests/live/e2_peer_stop_loop.py`, `tests/live/member_stop_loop.py`), 2 in `NOT_WIRED` (`tests/test_k121_dirop.py`, `tests/test_k128_writer_stall.py`); `tests/test_k106_halt_fsync_live.py` is in `NOT_WIRED` too |
| fault hooks the reproducers arm | `EFS_FAULT_RMDIR_HOLD_EMPTY_FILE`, `EFS_FAULT_CREATE_HOLD_PROPOSE_FILE`, `EFS_FAULT_REMOVE_HOLD_PREPARED_FILE` in `src/server/raft_host.c`; `EFS_FAULT_DIR_SPREAD_MIN` in `src/meta/dir_layout.c` |
| `python3 tests/test_cli_docs.py` | PASS: 43 `efs-mgmt` commands, 11 `efsd` and 9 `efs-fuse` options |

Not checked: no test was run (no Linux build on the Mac); the recipe check read the Makefile with `make -n` only.


## The runs

`SRC` is the candidate tree, `FAULTS` a second tree built with `make EFS_FAULTS=1 efsd efs-fuse efs-mgmt` (for `tests/faults/efsd` and `tests/faults/symlink-replay-client`), `SHA` the frozen commit, `DIR` an empty directory. Build both from `git archive SHA` as in the [freeze procedure](stage2-run-map-20261122.md#freeze-procedure). Hosts run Python 3.9. A run needs no particular host; only RDMA needs fstor007.

| Id | Command | Topology and transport | Pass rule | Time |
| --- | --- | --- | --- | --- |

| G | `make test-all` on the candidate tree (`make test` then `make test-long`; build with `make -j16 all efsd`, the second tree with `EFS_FAULTS=1` for `tests/faults/efsd`) | any host; TCP | rc 0 and `scripts/make_test_summary.sh` shows no NOTRUN or INCOMPLETE | 30 min (run map; the wave gate takes 11 to 14 min at `EFS_TEST_JOBS=8` on the gate hosts) |
| Q | `python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-N --candidate SHA --work DIR/w --out DIR/o` with N = 3, 6, 9 (Q3T, Q6T, Q9T); on fstor007 add `--rdma-dev mlx5_0` (Q3R, Q6R, Q9R). `QR` = the three RDMA cells | 3, 6, 9 members, one host, private ports; TCP and RDMA | every gate PASS; `topology` is NOTRUN until question 1 is answered | Q3 about 75 to 80 min, Q6 about 55, Q9 80 assumed. **Corrected Nov 26:** the 54 min for Q3 (V2, Nov 22, reduced fixture) did not include the `soak` (about 18 min) and `leader-placement` (10 min) gates that the cell runs now ([dry run](candidate-run-driver-20261124.md)) |
| OT, OR | `scripts/evidence/x6/own_runs.sh SRC FAULTS DIR/ot tcp`; RDMA: `RDMA_DEV=mlx5_0 RDMA_IP=<ipv4> scripts/evidence/x6/own_runs.sh SRC FAULTS DIR/or rdma` | 3 members (6 for K43), one host, TCP / RDMA | every line of `results.tsv` has rc 0 | 65 + 7 min TCP, 74 min RDMA (batch D and X6 estimates) |
| SC | `python3 tests/test_k38_shared_chunk_pressure.py --clients 2` at least 10 times, `EFS_TRANSPORT` set to tcp, then rdma | 3 members, 2 mounts | 0 EIO, no torn read in 10 of 10 | 10 min per transport |
| DC | `python3 scripts/decoder_check.py --jobs 26 --out DIR/decoder` with `DIR` on local disk (the targets of `make decoder-check`, all in parallel; on an NFS home the output writes would thin the fuzz time) | any host, gcc only, at least 52 cores (otherwise NOTRUN) | 26 of 26 targets rc 0 | 125 min. **Corrected Nov 26:** at the default 2 jobs the script needs at least 21,600 s (2 targets of 7,200 s, then 24 of 1,200 s), so the old 120 min could not finish; in parallel it is 7,200 s plus the build and up to 60 s, and every target keeps its duration |
| SAN | `tests/sanitizer_check.sh asan` (group `SANA`) and `tsan` (group `SANT`), TCP; the list needs no HCA | node9900 | 0 failed in both | 10 and 15 min (ceilings 900 and 1,200 s; the 18 min estimate for both was too short, [dry run](candidate-run-driver-20261124.md)) |
| E3 | `python3 tests/test_e3_catchup.py 3` and `5` | 3 and 5 members | 0 mismatches | 5 min each |
| SI | `scripts/evidence/x6/run_cmds.sh SRC FAULTS DIR/si si tcp scripts/evidence/task-ey/controller/h/tcp-h15.cmds`; RDMA: the same with `rdma` and `RDMA_DEV`, `RDMA_IP` (the file name says tcp; `run_cmds.sh` sets `EFS_TRANSPORT` from its argument, and no `rdma-h15.cmds` exists) | 3 members, stalled follower, production caps | RSS within bound through drain; every clean unmount rc 0 during the stall | up to 8 h each (deadline 28,800 s) |
| SK | `python3 scripts/soak.py --work DIR/s --out DIR/so --hours 4 --profile endurance --source SHA` (the `soak` gate runs the 15-minute rehearsal in `loopback-3`) | 5 to 7 members, TCP (corrected Nov 24: `scripts/soak.py` clears every `EFS_*` variable and sets `EFS_TRANSPORT=tcp`; there is no RDMA soak, so rows credited with one have TCP soak evidence only) | every acknowledged version and append reads back exact; no writer error | 4.5 h |
| Ha to Hh | `scripts/evidence/k12/create_lost_reply.py` (Ha), `scripts/evidence/k05/partition_client.py` (Hb), `scripts/evidence/k21/seven_clients.py` (Hc), `scripts/evidence/k33/addition_under_load.py` (Hd), `scripts/evidence/k118/local_rebuild.py` (He), `scripts/evidence/k17/c1_one_host.py --seconds 3600` (Hg), `scripts/evidence/k18/ior_hard.py` (Hh); each `cd FAULTS && python3 ... --work DIR/w` | 3 members, TCP or RDMA | the `VERDICT Kn PASS` lines | Ha 6 s, Hb 7 s, Hc 1 min, Hd 70 s, He 10 s, Hg 62 min, Hh see its page |
| K111 | `python3 scripts/evidence/k111/second_kill.py` at 3 and 5 members (flags per its docstring) | 3 and 5 members, TCP | every fsync returns 0 within its bound, every readback matches | unmeasured |
| K125 | `python3 tests/live/append_failover.py --root $T/run --port 19500 --rel $S --records 8000 --writers 4 --failover kill --interval 4 --first-event 3 --down 5` (no `--settle-before-fsync`) | 3 members | no fsync EIO inside an outage | about 3 min (estimate from the 8k lines) |
| K106 | `python3 tests/test_k106_halt_fsync_live.py` (in `NOT_WIRED`, by hand) | 3 members, `K106_QUOTA=16G` (30 runs) | any fsync or close error fails; 4 of 30 runs still fail on the fixed tree | about 32 min (measured Nov 26: 57 to 72 s per failing run with the default 1 GiB quota, which filled) |
| LF | `python3 scripts/evidence/k163/live_fence.py TREE 6`, six copies in parallel for load (one cluster of four members per copy) | 4 members, TCP, product tree only | 36 of 36 fences rc 0 (devel 3 of 36) | unmeasured; about 20 min (estimate) |
| RH | from the FAULTS tree: `python3 scripts/evidence/k164/rmdir_window.py`, `scripts/evidence/k164/held_create_rmdir.py`, `scripts/evidence/k164/rmdir_create_race.py`, `scripts/evidence/k166/rename_into_rmdir.py` | 3 members, 1 or 2 mounts, TCP | exit 0 on each (no defect); exit 2 is a setup failure, not a pass | under 5 min together (holds are 5 to 8 s) |
| PN | `python3 scripts/evidence/k159/unconsumed_pin.py` from the candidate tree (counts and timings only) | 3 members, 2 mounts | pins released within the open retry worker's limit; other mounts' rename, unlink and truncate not blocked | about 3 min |
| ML | `K161_SUITE=1 python3 scripts/evidence/k161/mkdir_create_loop.py` | 3 members, 1 mount | 0 failures (exit 0) | unmeasured |
| LOG | `grep -rl candidate-gone OUT` over every run directory | none | no sighting, or each explained | 1 min |

Most runs are the Nov 21 runs unchanged (Q, OT, OR, SC, DC, SAN, E3, SI, SK, Ha to Hh; their files all still exist). New or changed since Nov 21: G (it now also carries the K153 to K168 tests), K106, K111 and K125 (by hand, in no `.cmds` file), LF, RH, PN, ML and LOG.

### Live reproducers: can they run in the candidate tree?

| Reproducer (rows) | Runs in the candidate tree as it is? | Needs |
| --- | --- | --- |
| `scripts/evidence/k163/live_fence.py TREE ROUNDS` (K163) | Yes | The product tree only (`efsd`, `efs-mgmt`, `tests/live/ticket_put.py`); four private members, TCP; `TMPDIR` on the test host. No fault build, no hooks |
| `tests/test_k168_hint_down.py` (K168) | Yes, and it is already in `make test-long` (40 s budget) | A built tree. There is no live script under `scripts/evidence/k168/`, only `mutants.py` |
| `scripts/evidence/k164/rmdir_window.py`, `held_create_rmdir.py`, `rmdir_create_race.py` (K164) | Yes, from the FAULTS tree | `tests/faults/efsd` and `tests/faults/symlink-replay-client` (both in `TEST_SPECIAL_BINS`), FUSE, the hold hooks named above (present at this head), `EFS_FAULT_DIR_SPREAD_MIN`. Without the fault client they print `NOTRUN`. Exit 0 = no defect, 1 = defect, 2 = setup failure |
| `scripts/evidence/k166/rename_into_rmdir.py` (K166) | Yes, from the FAULTS tree | As K164; it searches about 400 directories (`K166_DIRS`) for a pair with equal lane shard and exits 2 when it finds none |
| `scripts/evidence/k159/unconsumed_pin.py` (K159) | Counts and timings only | Product tree; without the K159P trace lines it cannot show which pid held the pin |
| `scripts/evidence/k159/live_pin.py` (K159) | **No** | Needs `scripts/evidence/k159/trace_patch.py` applied to a *copy* of the tree (its docstring: never on a tree built for a gate), so it is not the candidate. The candidate run for K159 is `tests/test_k131_rename_open.py` (test-long) |
| `scripts/evidence/k161/mkdir_create_loop.py` (K161) | Yes | Fault build (`EFS_FAULT_DIR_SPREAD_MIN`), FUSE, 3 members; `K161_SUITE=1` runs the POSIX suite beside it |

K164 and K166 have no gate test that runs the real handlers: `tests/test_k164_rmdir_order.py` and `tests/test_k166_rename_dseq.py` are source checks with mutants (0.1 s on the Mac). The live scripts are the only run of the fixed handlers, and none is in `make test-long`, a `.cmds` file or the matrix.

## Rows by run

Tier a = a row-specific live command; b = the row's own named test is in the recipe; c = nothing row-specific (see Gaps). `G` = `make test-all`. A row lists every run that covers it.

| Row | State | Tier | Runs | Row title; what the run checks and what stays outside |
| --- | --- | --- | --- | --- |

| [K001](../k/K001.md) | VERIFY | a | OT | efsd stop is unbounded and reports a forced exit as success (W145): clean-stop.cmds: stuck worker, blocked handler, blocked stderr |
| [K002](../k/K002.md) | VERIFY | a | DC Q | Proposal RPC accepts metadata tags this build cannot apply: decoder-check 26 of 26; c5-protocol-live tag refusals; decision BT-1 stays the coordinator's |
| [K004](../k/K004.md) | VERIFY | a | Q | Client protocol declaration gate accepts undeclared clients: c5-protocol-live wire refusals on every member |
| [K005](../k/K005.md) | VERIFY | a | OT OR Hb | Unregistered session identities bypass fencing: k05 fence gate 2 of 2 (tcp-h14b / rdma-h14), partition_client.py; a physical link is not proven |
| [K006](../k/K006.md) | VERIFY | a | OT OR | Metadata apply is not fail-closed (W127-W131): W130 dir fault 3 of 3 (tcp-h03); RDMA pass is new |
| [K011](../k/K011.md) | VERIFY | a | Q | Span committed but fragment PUTs never landed (W55): e1-manifest, e4-scale, posix-durability: no `fetch published .* rc=-9` in any client log; BT-2 stays a decision |
| [K012](../k/K012.md) | VERIFY | a | Ha | O_EXCL create answered EEXIST: create_lost_reply.py: 5 lost-reply O_EXCL creates, no EEXIST |
| [K013](../k/K013.md) | VERIFY | a | Q3T OT | Folded span retry resurrects after history eviction (W88, W86): k13-tickets (TCP only, no RDMA mode); abandoned-upload collection |
| [K014](../k/K014.md) | VERIFY | a | Q3T OT OR | Multi-chunk publication is not atomic (torn reads, W77): k14-torn-read phases 1-7 need the EFS_FAULTS tree |
| [K015](../k/K015.md) | VERIFY | a | OT OR SK | Append reservation replay across leader changes; slow REPORT (W64, W52: W52 20k, step-down 8k, lost-reply 2k 12 of 12; cold-remount read and W52 A/B separate |
| [K016](../k/K016.md) | VERIFY | a | QR Q3T OT | Fragment integrity is not bound to identity (W75): RDMA cells read through the checked GET; fragment-integrity (TCP only) |
| [K017](../k/K017.md) | VERIFY | a | Hg | STALE replay convergence: C1 passed, pub-stale criterion open (0a, D27: c1_one_host.py 3600 s: `pub-stale` criterion is the coordinator's decision first |
| [K018](../k/K018.md) | VERIFY | a | Hh | Fold/GC data loss (W54, W38): distinct-host RDMA gate not run: ior_hard.py: 4 ranks on 1 mount, 36 on 9; ior from the shared ORCD home |
| [K019](../k/K019.md) | VERIFY | a | Q3T OT | GC final drain and lost-ledger reconciliation (W61, W62, W63): gc-reclamation; final-drain on the alpha profile is decision BT-5 |
| [K020](../k/K020.md) | VERIFY | a | Q | Capacity reporting wrong on any node count; silent protection debt (W4: b-checks at 3, 6, 9; per-disk free space of separate disks is not proven on one filesystem |
| [K021](../k/K021.md) | VERIFY | a | Hc | Concurrent RDMA failures and blocked clean stop (W119, W65): seven_clients.py; flock tests failed in 6 of 11 dry runs (K146 follow-up) |
| [K022](../k/K022.md) | VERIFY | a | SI | Raft follower memory and lag are not bounded (W23): snapshot import at production caps, TCP and RDMA, up to 8 h each |
| [K028](../k/K028.md) | FIXED | b | G | W151 the code caps a cluster at four nodes (`EFS_MAX_NODES`, `EFS_MD_R: `tests/test_member_limit.py` (F14): 16 members form and work, a 17th joiner is refused, all 16 report 16 members; `./tests/test_placement` (the 16-node ring, placement tests added by `a2942cb0f`); the 6 and 9 member cells exercise more than four nodes live |
| [K029](../k/K029.md) | VERIFY | a | OT OR SK | Append path stalls near zero for minutes without a leader change: append gates; 4 h endurance soak: no stall near zero |
| [K031](../k/K031.md) | FIXED | b | G OR | Devel RDMA clients lose larger replies: `tests/test_rdma_fork_poller.py` asserts the source order (session start after fork and setsid, before `fuse_session_new`; a foreign process is refused, fail closed); `./tests/test_rdma_message` the framing. Source checks only: the larger-reply behavior is covered live by the RDMA own-run batch OR and the RDMA cells, not by a row-specific test |
| [K033](../k/K033.md) | VERIFY | a | Q Hd | Simple startup and safe online node addition incomplete (W157): a13-node-addition; addition under load; cross-subnet cannot run on one host: decision |
| [K034](../k/K034.md) | VERIFY | a | Q OT OR | Acknowledged files unreadable (EIO) while one member stops in order: b6-member-down cascade; test_k33_payload x20 and the loaded clean-stop loop |
| [K035](../k/K035.md) | VERIFY | a | OT OR | fsync returns EIO while any storage member is down (F22): test_k35_fsync_degraded; a silent host stays unproven (SIGSTOP is the closest form) |
| [K036](../k/K036.md) | VERIFY | a | OT OR | Store stays recovery uncertain after an unclean stop; fsync EIO (F23): test_k36_recovery, test_k36_segment_recovery 3 of 3; power loss deferred (D45) |
| [K037](../k/K037.md) | VERIFY | a | OT OR | Packed segment with a missing fragment is never re-protected: test_k37_segment_rebuild 3 of 3 |
| [K038](../k/K038.md) | VERIFY | a | SC Hh | ior hard shared-file write returns EIO after a STALE REPORT (W161): test_k38_shared_chunk_pressure --clients 2 x10; ior hard --cases 8:2; user acceptance still owed |
| [K039](../k/K039.md) | VERIFY | a | OT OR | write and fsync return EIO with one member down on a 4-member cluster: test_k35_fsync_degraded cases 7 and 8 |
| [K040](../k/K040.md) | VERIFY | a | SC | Two FUSE clients writing one shared file get EIO from unit BUSY (W162): two-mount shared-chunk pressure x10, TCP and RDMA, 0 EIO |
| [K041](../k/K041.md) | VERIFY | a | OT OR | Packer writes a segment degraded to a member stopped 27 s earlier: test_k41_packer_placement x10, test_k33_growth x10 |
| [K042](../k/K042.md) | VERIFY | a | OR Q | Clean unmount fails its session revoke with BUSY (append-reap-owed): e2 stop loop 3 x 20 clean stops (rdma-k42-e2.cmds); e2-client-stop in every cell |
| [K043](../k/K043.md) | VERIFY | a | OT OR SK | write returns EBUSY and close EIO when one of six members is SIGKILLed: coordinator-kill test; 4 h RDMA soak with the kill schedule |
| [K044](../k/K044.md) | VERIFY | a | Q Hd | Retired-seed MKFS answers BUSY after online addition (W167): a13-node-addition (seed down); addition_under_load.py |
| [K045](../k/K045.md) | FIXED | b | G | A follower that had installed a snapshot received a delayed AppendEntr: named: test_raft |
| [K046](../k/K046.md) | FIXED | b | G | A replica with `raft-resync` requested could still win an election: named: test_raft, test_w130_dir_fault |
| [K047](../k/K047.md) | FIXED | b | G | A packed read with one returned (down-marked) holder answering NET, on: named: test_get_integrity, test_k36_segment_recovery |
| [K048](../k/K048.md) | VERIFY | a | OT OR | Healthy-quorum listing misses a name with one replica halted (W130): W130 listing storm 3 of 3; ao-readdir gate |
| [K049](../k/K049.md) | VERIFY | a | SAN | RDMA request dispatch uses misaligned casts and UBSan stops the daemon: asan then tsan; `rdma_handler_alignment` is a unit test and needs no HCA |
| [K050](../k/K050.md) | VERIFY | a | OT OR | RMDIR returns EBUSY after a fixed sixteen-attempt admission BUSY cap: rdma-dirops.cmds and the dir-ops lines of tcp-h08 |
| [K054](../k/K054.md) | FIXED | b | G | Member-down clean unmount: named: test_k37_segment_rebuild, test_k54_member2_unmount, test_k54_member_down_fence |
| [K055](../k/K055.md) | FIXED | b | G | Task AI real-RDMA full gate on fcstor015: `EFS_B6_MODES=slow python3 tests/test_b6_unavailable.py` (in the recipe): the slow member answers its COMMIT past the 60 s deadline and the write must end with a durable degraded mark or EIO is the failure; real-RDMA case rides on QR |
| [K061](../k/K061.md) | FIXED | b | G | Task BA audit: named: test_ba_upload_retire |
| [K062](../k/K062.md) | FIXED | b | G | Task BB: `tests/test_client_metadata_authority.py` (line 91: a newer peer size is adopted once no local data owns EOF, `out.size==0`); the mounted matrix `tests/live/bb_overlay_authority.py` is in no recipe |
| [K063](../k/K063.md) | FIXED | b | G | Task BB: `tests/test_client_metadata_authority.py` (line 82: a chmod to the cached value still reaches the owner, `mutations==1`; unlink and truncate use the same harness); the mounted same-value controls are in `tests/live/bb_overlay_authority.py`, in no recipe |
| [K064](../k/K064.md) | FIXED | b | G | Task BB: `tests/test_readdir_permission_authority.py` (line 60: `efs_fuse_access_ino(99,W_OK)==-EACCES` with one fresh call and no local call; line 61: an authority error is returned as `-EBUSY`) |
| [K066](../k/K066.md) | FIXED | b | G | Task EIO: named: test_append_reservation_reply |
| [K069](../k/K069.md) | FIXED | b | G | Task EIO: named: test_attribute_authority_errno |
| [K070](../k/K070.md) | FIXED | b | G | Task EIO: named: test_create_credentials |
| [K072](../k/K072.md) | FIXED | b | G | Task AE: named: test_pump_logging |
| [K074](../k/K074.md) | FIXED | b | G | Task AO: named: test_ao_readdir_live, test_dir_migrate_visibility, test_meta_apply |
| [K075](../k/K075.md) | FIXED | b | G | Task AO: named: test_ao_readdir_live, test_dir_migrate_route, test_forward_once |
| [K079](../k/K079.md) | FIXED | b | G | Task BI/AE: named: test_stop_blocked_stderr |
| [K080](../k/K080.md) | FIXED | b | G | Task BI/AB: named: test_pump_logging |
| [K081](../k/K081.md) | FIXED | b | G | Task BL: named: test_pump_logging |
| [K082](../k/K082.md) | FIXED | b | G | Task BR (batch F rehearsal, TSan lane): named: test_k36_recovery |
| [K083](../k/K083.md) | FIXED | b | G | Task BR: named: test_d4_progress |
| [K084](../k/K084.md) | FIXED | a | SAN | Task BR: `make asan-check` and `make tsan-check` (`tests/sanitizer_check.sh`): lanes `kv_lsm`, `pack_ledger_recovery`, `k36_recovery` and `d4_progress` must report no UBSan finding; NOTRUN without the sanitizer runtime. Not in `make test-all` |
| [K085](../k/K085.md) | FIXED | b | G | Task BM: named: test_k37_segment_rebuild |
| [K086](../k/K086.md) | FIXED | b | G | Task CE: named: test_bench_published |
| [K087](../k/K087.md) | FIXED | b | G | Task CI: named: test_store_durability |
| [K088](../k/K088.md) | FIXED | b | G | Task CJ: named: test_bench_published, test_k88_chunk_hints, test_k88_chunk_hints_live |
| [K089](../k/K089.md) | FIXED | b | G | Task DA: named: test_raft, test_stop_progress |
| [K090](../k/K090.md) | FIXED | b | G | Task DA: named: test_b6_unavailable, test_k22_snapshot_import, test_k90_unmount_enospc |
| [K091](../k/K091.md) | FIXED | b | G | Task DH: named: test_member_limit |
| [K092](../k/K092.md) | FIXED | c | - | Task DH: No test asserts that an all-NOT_FOUND read returns without the 100 ms sleep. Only a measurement: `tests/test_k38_shared_chunk_pressure.py` first read 0.56 to 1.01 s (evidence page); a command would be a new unit test, which is product test code |
| [K093](../k/K093.md) | FIXED | b | G | Task DH, TSan on `tests/test_member_limit.py` (node9900, base `104eb5e: named: test_member_limit |
| [K094](../k/K094.md) | FIXED | b | G | Task DH: named: test_host_read_deadline, test_k38_shared_chunk_pressure, test_peer_pool_deadline |
| [K095](../k/K095.md) | FIXED | b | G | Task DJ: named: test_k38_protection_now, test_put_quota_reclaim |
| [K096](../k/K096.md) | FIXED | b | G | Task DQ (follow-up of Task DK's `efs-bench` measurement): named: test_host_read_deadline, test_k96_status_slots_live, test_peer_pool_deadline |
| [K097](../k/K097.md) | FIXED | b | G | Task DR (follow-up of Task DQ): named: test_k96_status_slots_live |
| [K098](../k/K098.md) | FIXED | b | G | Task DS (follow-up of Task DR): named: test_k96_status_slots_live |
| [K099](../k/K099.md) | FIXED | b | G | Follow-up of Task DS: named: test_k96_status_slots_live |
| [K100](../k/K100.md) | FIXED | b | G | Task DX (follow-up of Task DU, K94 "Limits"): named: test_peer_pool_deadline |
| [K101](../k/K101.md) | FIXED | b | G | Task EC (found by the before-reading of the `.find` result cache owner: named: test_find_res_interface |
| [K102](../k/K102.md) | VERIFY | a | OT | Failed write of a removed inode is retried forever; clean stop refused: test_k102_removed_inode_flush 3 of 3 (clean-stop.cmds) plus e2-client-stop |
| [K103](../k/K103.md) | FIXED | b | G | Task FB (found while diagnosing K38, Nov 10): named: test_raft |
| [K104](../k/K104.md) | FIXED | b | G | Wave 70 merge gate (Nov 10, node9900, `b4bafedae`): named: test_ao_readdir_live, test_client_leader_forget, test_remote_cmd_halted_peer |
| [K105](../k/K105.md) | VERIFY | a | LOG | Packer read error on a fresh small file fails D4 (cause inferred): grep every run's logs for `candidate-gone`; a sighting must be explained |
| [K106](../k/K106.md) | VERIFY | a | K106 | Request in flight to a halted member waits the 30 s transport timeout: `tests/test_k106_halt_fsync_live.py` is by hand (still fails 4 of 30); REPORT_CHUNKS, the PUT dial and segment/pack reads have no scenario |
| [K107](../k/K107.md) | FIXED | b | G | Wave 72 merge (Nov 10, amd, TSan lane): named: test_k96_status_slots_live |
| [K108](../k/K108.md) | VERIFY | a | SI | Snapshot import holds the whole key diff in memory (13.41 GiB peak): RSS bound through drain; kill before the snapshot record and the non-apply writer audit stay separate |
| [K109](../k/K109.md) | VERIFY | a | SI | A stalled member's storage-fence error fails every clean unmount: clean unmounts during the stall at production caps |
| [K110](../k/K110.md) | FIXED | a | OT | fsync returns EIO after sequential SIGKILLs of members: k110-settled-tcp.cmds is in the TCP batch; `own_runs.sh` rdma list omits k110-settled-rdma.cmds (file exists) |
| [K111](../k/K111.md) | VERIFY | a | K111 | fsync stays EIO for good after a second kill inside a barrier window: `scripts/evidence/k111/second_kill.py` is in no .cmds file: by hand, 3 and 5 members |
| [K112](../k/K112.md) | VERIFY | a | OR OT | One of three RDMA stop loops refused 20 of 20 clean stops (20 s budget: e2 stop loop 3 x 20 RDMA, 20 TCP |
| [K113](../k/K113.md) | VERIFY | a | SI | Snapshot rejoin never completes under sustained load (import restarts): rejoin under sustained load at the 512 MiB window |
| [K114](../k/K114.md) | FIXED | b | G | Reply waits outside the K106 (a) cut still last the 30 s timeout: named: test_k114_false_cut, test_k114_read_sites, test_k114_read_sites_live |
| [K115](../k/K115.md) | FIXED | b | G | TCP receive ignores its receive timeout under an RPC deadline: `./tests/test_tcp_recv_timeout` (real `efs_recv_all` over a socketpair: `ETIMEDOUT` within 250 to 1500 ms for a 300 ms receive bound under a 3 s deadline and for a 300 ms deadline under a 30 s bound) and `tests/test_net_receive_deadline.py`; the live COMMIT-silence effect has no run |
| [K116](../k/K116.md) | FIXED | b | G | After a restart older folded L0 values win over a newer flush: named: test_kv_fold_reopen, test_kv_manifest_order |
| [K117](../k/K117.md) | FIXED | b | G | Recovery ledger sweep removed the temp file of a seal in progress: named: test_recovery_seal_race |
| [K118](../k/K118.md) | VERIFY | a | He | Local fragment rebuild skipped the degraded-mark check and retire mark: local_rebuild.py: node 3 leads both groups |
| [K119](../k/K119.md) | FIXED | b | G | A failed snapshot import blocks the member until a leader sends an ima: named: test_raft_store, test_snap_import_pump; a live failed-import run and a SIGKILL restart mid-import: no script |
| [K120](../k/K120.md) | FIXED | b | G | A blocking FLOCK that is sent again queues a second waiter: named: test_k120_flock_resend, test_u4_wait_join |
| [K121](../k/K121.md) | FIXED | b | G | A mutation the caller gave up on can still be applied later: named: test_k121_client_refresh, test_k121_decision_rows, test_k121_dup_entry |
| [K122](../k/K122.md) | FIXED | b | G | A late REPORT copy can publish a superseded object over a newer one: named: test_k122_flush_direct, test_k122_late_report, test_k122_report_loop |
| [K123](../k/K123.md) | FIXED | b | G | TSan lane: packer moves none of the refused files after a member retur: named: test_k37_segment_rebuild |
| [K124](../k/K124.md) | FIXED | b | G | TSan: unsynchronized retire counters (finisher against recovery thread: named: test_txn_decision_sweep |
| [K125](../k/K125.md) | FIXED | a | K125 | fsync in a member outage is EIO although the missing slot was rebuilt: `append_failover.py ... --failover kill` WITHOUT `--settle-before-fsync` is line 4 of task-ey/controller/h/tcp-h01.cmds; not in `own_runs.sh` |
| [K126](../k/K126.md) | FIXED | b | G | An UNLINK or RENAME the caller gave up on is applied later: named: test_k126_client_refresh, test_k126_rename_guard, test_k126_rename_split_absent |
| [K127](../k/K127.md) | FIXED | b | G | A dirty member at the image's own index is not repaired by that image: named: test_raft, test_snap_import_pump; a live run with a real K119 mark: no script |
| [K128](../k/K128.md) | FIXED | b | G | utimens on a file under write returns EIO and stalls the writer: named: test_k128_utimens_writer |
| [K130](../k/K130.md) | FIXED | b | G | A whole-chunk rewrite after a small write of the chunk fails fsync: named: test_k130_rewrite_after_span, test_stale_recovery |
| [K131](../k/K131.md) | FIXED | b | G | open() fails ENOENT while another mount renames over the name: named: test_k131_open_gone, test_k131_rename_open |
| [K132](../k/K132.md) | FIXED | b | G | A session's own append and REPORT transactions block each other: named: test_append_owner_guard |
| [K133](../k/K133.md) | FIXED | b | G | Stores grow without bound while mounted clients rewrite one chunk: named: test_k133_orphan_bodies |
| [K135](../k/K135.md) | FIXED | b | G | A refused full-chunk PUT leaves its cache entry clean, never retried: named: test_put_window_callers; a live reproduction on devel: no script (w123 branch saw it) |
| [K136](../k/K136.md) | FIXED | b | G | An apply reads the other Raft group: members diverge at one index: named: test_k136_create_capture, test_k136_create_stamp, test_k136_digest_kinds |
| [K137](../k/K137.md) | FIXED | b | G | Two mounts appending to shared files stall and fail with EIO: named: test_k137_foreign_hold, test_k137_shared_append, test_k137_status_map |
| [K138](../k/K138.md) | FIXED | b | G | Unlink or rmdir racing the start of a directory split returns EIO once: named: test_k138_replay, test_k138_split_admission, test_namespace_session |
| [K139](../k/K139.md) | FIXED | b | G | A member deletes a fragment for any well-formed ticket from any peer: `tests/test_put_orphan_proof.py` (mask 0x2a only for the bytes the orphan record holds, one ReadIndex, a read error or a non-leader refuses and deletes nothing) and `./tests/test_put_orphan_server` |
| [K140](../k/K140.md) | FIXED | b | G | K133 stream certificate files are never removed: named: test_put_stream_sweep, test_recovery_stream_sweep |
| [K142](../k/K142.md) | FIXED | b | G | Appenders waiting on a shared file are served in no order: named: test_append_queue, test_k142_ordered_wait; order across nodes with different leaders; more than 16 mounts |
| [K143](../k/K143.md) | FIXED | b | G | Ordered appends hand a shared file over after one or two records: `tests/test_append_burst_clock.py` (a write queued 5 s for the file does not use its second; pre-K143 clock mutant fails) and `tests/test_k137_shared_append.py` (3 mounts, every record once); the owed more than 16 mounts and slow-REPORT fault have no script |
| [K144](../k/K144.md) | VERIFY | a | E3 Q3T | A returning member served wrong bytes for an acknowledged file shortly: test_e3_catchup.py 3 and 5: 0 mismatches; e3-turnover |
| [K145](../k/K145.md) | FIXED | b | G | qualify.py loopback stop gates refuse the stop when the caller's TMPDI: tests/test_qualify_driver.py (Linux; the K145 case at line 728) |
| [K146](../k/K146.md) | VERIFY | a | OT OR G | The K5 fence gate's POSIX step fails flock_unlock_on_close with EAGAIN: k05 fence gate on a fresh tree (tcp-h14b, rdma-h14); test_k21_flock_admission |
| [K147](../k/K147.md) | FIXED | a | Q | The D4 gate gets ENOSPC on five loopback members far below quota: d4-progress at 3, 6, 9 (the old repro was loopback-5) |
| [K148](../k/K148.md) | FIXED | a | OT | A REPORT retried after its coordinator was SIGKILLed answers BUSY for : append_failover combined-2k (k110-settled-tcp.cmds); a slow but live coordinator has no live test |
| [K149](../k/K149.md) | FIXED | b | G | A rename reads the victim's inode row before its group's ReadIndex: named: test_k149_rename_stale_victim, test_k149_rename_victim_order |
| [K152](../k/K152.md) | FIXED | b | G | fsync returns EIO when two forwarded batches of one REPORT are answere: named: test_k152_double_stale, test_pub_unit_forward_abort |
| [K153](../k/K153.md) | VERIFY | b | G SC | A write under capacity pressure polls with 100 ms sleeps for up to 30 : test_pressure_signals, test_pressure_contention, `scripts/evidence/k153/pressure_mutants.py` (15 mutants) by hand |
| [K154](../k/K154.md) | FIXED | b | G | A remove retried after a split to another group can delete a re-create: named: test_k154_foreign_retry, test_k154_prepared_retry |
| [K155](../k/K155.md) | FIXED | b | G | No server-side way to find the session that holds an append reservatio: named: test_k129_dead_appender |
| [K156](../k/K156.md) | VERIFY | a | G Q3T | A LOOKUP of an existing directory can return EIO with no cause logged: test_ao_readdir_live (test-long), ao-readdir gate; `tests/live/member_stop_loop.py` is not in the recipe |
| [K157](../k/K157.md) | VERIFY | a | G Q6T | Client stop returns while the old efs-fuse still holds the mount lock: qualify on a 6-member cell `--gates d4-progress,posix-durability`; test_k157_stop_lock, test_client_processes |
| [K159](../k/K159.md) | VERIFY | a | G PN | An open that meets a second replacement of the name returns ESTALE: test_k131_rename_open (test-long); unconsumed_pin.py counts only; live_pin.py needs trace_patch.py on a copy |
| [K160](../k/K160.md) | FIXED | b | G | TSan data race between host_hosts and attach_replica: named: test_k160_hosted_slot |
| [K161](../k/K161.md) | VERIFY | a | G ML | A create returns ENOENT right after a successful mkdir of its parent, : `scripts/evidence/k161/mkdir_create_loop.py` with K161_SUITE=1 |
| [K162](../k/K162.md) | FIXED | b | G | An unlock while the same descriptor's lock request waits later release: named: test_k21_flock_admission |
| [K163](../k/K163.md) | VERIFY | a | G LF | A session fence right after a member is killed can end incomplete with: test_k54_member_down_fence, test_k163_stale_hint; `scripts/evidence/k163/live_fence.py TREE 6` |
| [K164](../k/K164.md) | VERIFY | a | G RH | A create during rmdir's emptiness check can outlive the directory: test_k164_rmdir_order is a source check; live: `scripts/evidence/k164/rmdir_window.py` (fault build, holds) |
| [K166](../k/K166.md) | VERIFY | a | G RH | A rename into a hashed directory can slip past its rmdir's guard: test_k166_rename_dseq is a source check; live: `scripts/evidence/k166/rename_into_rmdir.py` |
| [K168](../k/K168.md) | VERIFY | b | G | A NOT_PRIMARY hint can name a member that is down: test_k168_hint_down (test-long, live four members), test_k168_hint_unit, test_k168_hint_writers |
| [K173](../k/K173.md) | OPEN | a | Q | The `d4-progress` drain races idle pack compaction: gate d4-progress in every Q cell, beside K147; added Nov 26 after the dry run, not in the counts on this page |

## Runs by row group

| Run | Rows it covers | Count |
| --- | --- | ---: |
| G | K028, K031, K045, K046, K047, K054, K055, K061, K062, K063, K064, K066, K069, K070, K072, K074, K075, K079, K080, K081, K082, K083, K085, K086, K087, K088, K089, K090, K091, K093, K094, K095, K096, K097, K098, K099, K100, K101, K103, K104, K107, K114, K115, K116, K117, K119, K120, K121, K122, K123, K124, K126, K127, K128, K130, K131, K132, K133, K135, K136, K137, K138, K139, K140, K142, K143, K145, K146, K149, K152, K153, K154, K155, K156, K157, K159, K160, K161, K162, K163, K164, K166, K168 | 83 |
| OT | K001, K005, K006, K013, K014, K015, K016, K019, K029, K034, K035, K036, K037, K039, K041, K043, K048, K050, K102, K110, K112, K146, K148 | 23 |
| OR | K005, K006, K014, K015, K029, K031, K034, K035, K036, K037, K039, K041, K042, K043, K048, K050, K112, K146 | 18 |
| Q | K002, K004, K011, K020, K033, K034, K042, K044, K147 | 9 |
| Q3T | K013, K014, K016, K019, K144, K156 | 6 |
| SI | K022, K108, K109, K113 | 4 |
| SK | K015, K029, K043 | 3 |
| SC | K038, K040, K153 | 3 |
| Hh | K018, K038 | 2 |
| Hd | K033, K044 | 2 |
| SAN | K049, K084 | 2 |
| RH | K164, K166 | 2 |
| DC | K002 | 1 |
| Hb | K005 | 1 |
| Ha | K012 | 1 |
| QR | K016 | 1 |
| Hg | K017 | 1 |
| Hc | K021 | 1 |
| LOG | K105 | 1 |
| K106 | K106 | 1 |
| K111 | K111 | 1 |
| He | K118 | 1 |
| K125 | K125 | 1 |
| E3 | K144 | 1 |
| Q6T | K157 | 1 |
| PN | K159 | 1 |
| ML | K161 | 1 |
| LF | K163 | 1 |

Rows per run (a row with several runs counts in each): G 83, OT 23, OR 18, Q 9, Q3T 6, SI 4, SK 3, SC 3, Hh 2, Hd 2, SAN 2, RH 2, DC 1, Hb 1, Ha 1, QR 1, Hg 1, Hc 1, LOG 1, K106 1, K111 1, He 1, K125 1, E3 1, Q6T 1, PN 1, ML 1, LF 1.

## Gaps: rows no existing command covers

1 row has no command that asserts its fix: K092. Eleven rows were first listed here because neither the row nor a `test_kNNN*` file name points to a test; a second pass (the tests' assertions, the recipe, `git log -S` on the row's identifiers and the commit that fixed it) placed ten of them, as below. K028, K031, K055, K062, K063, K064, K115, K139 and K143 are covered by a named recipe test (tier b); K084 is covered by the sanitizer gates (tier a, run `SAN`, not in `make test-all`); K092 stays uncovered.

| Row | Covered by | Assertion or gap | What it needs |
| --- | --- | --- | --- |
| K028 | `tests/test_member_limit.py`, `./tests/test_placement` | 16 members form and work, a 17th joiner is refused; the 16-node placement ring | `make test-all` |
| K031 | `tests/test_rdma_fork_poller.py` (source order), `./tests/test_rdma_message`; live: OR and the RDMA cells | session start after fork and `setsid()`, a foreign process refused; no row-specific live run for the 453-byte reply | `make test-all`; OR on fstor007 |
| K055 | `EFS_B6_MODES=slow python3 tests/test_b6_unavailable.py` | slow COMMIT past 60 s ends in a durable degraded mark, not EIO | `make test-all`; real RDMA: QR on fstor007 |
| K062 | `tests/test_client_metadata_authority.py` | a newer peer size is adopted once no local data owns EOF; the mounted discarded-byte matrix is not in the recipe | `make test-all`; the mounted matrix: `EFS_TRANSPORT=tcp python3 tests/live/bb_overlay_authority.py --source SRC --output DIR` (`--source` is a tree built with `make -j8 all tests/faults/efsd`; three members, two FUSE clients; no line in a `.cmds` file yet) |
| K063 | `tests/test_client_metadata_authority.py` | a chmod to the cached value reaches the owner (`mutations==1`) | `make test-all`; mounted controls as K062 |
| K064 | `tests/test_readdir_permission_authority.py` | `efs_fuse_access_ino(99,W_OK)==-EACCES` from fresh metadata, authority errors returned | `make test-all` |
| K084 | `tests/sanitizer_check.sh` (`make asan-check`, `make tsan-check`), run SAN | lanes `kv_lsm`, `pack_ledger_recovery`, `k36_recovery`, `d4_progress` report no UBSan finding | a host with the sanitizer runtime (NOTRUN without) |
| K092 | none | no test asserts the read returns without the 100 ms sleep; only the measured first read 0.56 to 1.01 s on the evidence page | a new unit test (product test code); or close on the evidence page, the row blocks no alpha |
| K115 | `./tests/test_tcp_recv_timeout`, `tests/test_net_receive_deadline.py` | `efs_recv_all` ends with `ETIMEDOUT` between 250 and 1500 ms at a 300 ms receive bound, under a 3 s deadline and under a 300 ms deadline with a 30 s bound; the live COMMIT-silence run is "not run" | `make test-all` |
| K139 | `tests/test_put_orphan_proof.py`, `./tests/test_put_orphan_server` | the proof mask is set only for bytes the record holds, one ReadIndex, a read error or a non-leader refuses and deletes nothing | `make test-all` |
| K143 | `tests/test_append_burst_clock.py`, `tests/test_k137_shared_append.py` | a write queued 5 s does not use its second (the pre-fix clock mutant fails); 3 mounts append every record once | `make test-all`; more than 16 mounts and a slow-REPORT fault: no script |

By-hand rows: K106 has `K106_EXPECT_VERDICTS=2 python3 tests/test_k106_inflight_live.py commit` in the recipe, but its halt-fsync gate `tests/test_k106_halt_fsync_live.py` is by hand (in `NOT_WIRED`) and still fails 4 of 30, so it needs a decision whether those failures block. K111 (`scripts/evidence/k111/second_kill.py`) and K125 (the unsettled kill line of the `tcp-h01.cmds` file under `scripts/evidence/task-ey/`) each need one line in `scripts/evidence/x6/own_runs.sh` (tcp), as for K110. None of the three closes on a document: each has a command that would cover it.

No row closes on a document alone, except that K092 could, if the user accepts the measurement.


Live runs that a row owes and **no script or fixture covers**:

| Row | Missing | What would close it |
| --- | --- | --- |
| K119, K127 | A live failed-import run and a SIGKILL mid-import; a live run with a real K119 mark | A script (the SI fixture imports snapshots but never fails one) |
| K135 | A live reproduction on devel (seen once, on the w123 branch) | A script; the existing driver read exact data in all three modes |
| K142, K143 | More than 16 mounts on one file; order across nodes when the two groups have different leaders | A fixture with more than 16 mounts |
| K106 | REPORT_CHUNKS, the PUT dial and segment and pack reads have no halt scenario; RDMA keeps the old wait; the live test still fails 4 of 30 | Scenarios, and a decision whether the 4 of 30 failures block |
| K128 | The writer-stall reproducer (`tests/test_k128_writer_stall.py`, in `NOT_WIRED`) shows an open limit | None: it documents a known limit |
| K148 | A slow but live coordinator has no live test | A fault that delays one coordinator reply |
| K153 | No fail-fast ENOMEM for a request above the budget; no live pressure run over a mount | A pressure test over a mount (SC covers shared chunks only) |
| K159 | Other kernels than Linux 5.14, a non-zero `entry_timeout`, threads with different tids, a pin across a session fence | Hosts with other kernels; a variant of `tests/test_k131_rename_open.py` |
| K163 | A member that refuses the protocol declaration | A fault member in `LF` |
| K164, K166 | No gate test runs the real handlers | Wire `RH` into a `.cmds` file or the matrix |
| K106, K111, K125 | In no `.cmds` file or gate: by hand only | A line in `own_runs.sh` (tcp), as for K110 |
| K110 | The `own_runs.sh` rdma list does not include `k110-settled-rdma.cmds` (the file exists) | Add it to the list |
| K156 | `tests/live/member_stop_loop.py` is in no recipe | A line in a `.cmds` file |

## Total wall time on two hosts

node9900 (TCP) and fstor007 (RDMA) in parallel, from the times in the run table (measured where marked there, otherwise estimates; not a forecast of PASS).

| Host | Runs | Minutes |
| --- | --- | ---: |
| node9900 (TCP) | G 30, Q3T 79, Q6T 52, Q9T 80, K106 32, OT 72, SC 10, E3 10, Ha to He 3, Hg 62, RH 5, PN 3, LF 20, K125 3, K111 and ML (unmeasured; 30 each assumed), SAN 25 | about 546 (9.1 h) |
| node9900, SI over TCP | up to 480 (deadline; never measured) | up to +8 h |
| fstor007 (RDMA) | Q3R 75, Q6R 55, Q9R 80, OR 74, SC 10, DC 125, SK 270 | about 688 (11.5 h) |
| fstor007, SI over RDMA | up to 480 | up to +8 h |
| **Per host, in parallel** | | **9.1 h and 11.5 h without SI; 17 h and 19.5 h with the SI ceilings** |

The run map's 11 h counts only the Stage 2 gates (Q cells, E4 at defaults, the soak). The Nov 21 plan counted the Stage 1 runs too and said 17 h wall (node9900 14 h, fstor007 17 h). This plan is about 2 h longer on both hosts at the SI ceilings, from the new reproducers and from `G` carrying nine more tests. The Q cells and the soak serve both plans, so a combined pass is not the sum: they run once.

## Reproduction

1. Build the candidate and the FAULTS tree from `git archive SHA` on node9900 or fstor007 (one gzipped upload: `COPYFILE_DISABLE=1 git archive SHA | gzip | orcd HOST "tar -xz -C DIR"`).
2. `python3 scripts/qualify.py plan --matrix scripts/qualify_matrix.json --check`; `python3 tests/test_make_test_recipe.py`; `python3 tests/test_cli_docs.py`.
3. The run table's commands, one `screen` per run with `SCREENDIR=$HOME/.screen`; raw output outside Git (`~/efs-artifacts/`).
4. Clean up with `~/bin/edelete --force --delete DIR`; stop leftovers by exact pid.

## Limitations and remaining gates

Nothing here ran on a frozen candidate. No test or script in the table was executed by this task; the tier counts come from reading row files, file names, the `make -n` recipes and the `.cmds` files. A row's file may name a test I did not match by name, so the c-tier is a lower bound on coverage. The ten user questions of the run map still wait; the runs depend on four of them: 1 (the `topology` verdict), 2 (more member counts for the live harnesses), 3 (RDMA for `k13-tickets`, `fragment-integrity`, `d5-expiry`) and 4 (the E4 fixture and the soak length). The second pass on the 14 rows read the assertions and `git log -S` hits but did not run them; the tier-b placement of K028, K031, K055, K062, K063, K064, K115, K139 and K143 rests on that reading.
