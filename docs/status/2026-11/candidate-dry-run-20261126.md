# Candidate dry run, Nov 26 (Task S6)

**Verdict: FAIL.** 29 rows FAIL, 101 PASS, 7 NOTRUN. This was a dry run: no candidate is frozen, it moves no K row, checklist mark or ledger entry,
and **no row may move to VERIFIED on its `OR` repetitions** (RDMA transport is shown for 4 of 72 of them).

- **Purpose and gate:** run the [candidate run plan](candidate-run-plan-20261124.md) once on one TCP and one RDMA host
  through the [driver](candidate-run-driver-20261124.md), to find broken commands and failing rows before the candidate.
  Left out (coordinator): `SK`, `SR` (4 h soaks), `SIT`, `SIR` (8 h stalled follower). K022, K108, K109 and K113 depend
  only on those and read NOTRUN.
- **Product and driver:** devel `6ede10a1e`; driver commit `dade73e1d` (branch `claude/s6-phase2-wave126`), applied to
  the base archive as a `git diff` (no product source differs). Binaries report `efsd dade73e1d`.
- **Inputs (sha256):** base archive `f27d080809de4aeeeed75712e8af6b09f2c5f51a768b6fa4a82a8d526bb01d59`, driver patch
  `e23add1748a56f830cfa2390ebe5c1c875fd5adfc1e832b1dbae9059db266fda`,
  [`dry_run_host.sh`](../../../scripts/evidence/s6/dry_run_host.sh) as run
  `48510b06a2fd9b5016557833dcc9e8c9a04d130d382182950ee8b067ede66948`. Made with `git archive --format=tar.gz 6ede10a1e`
  and `git diff --binary 6ede10a1e dade73e1d -- . ':!graphify-out' | gzip`. The times in the `.rc` lines below are
  host-local (UTC-5).

| host | `efsd` (SRC) | `efsd` (`EFS_FAULTS=1` tree, `efsd`) |
| --- | --- | --- |
| node9900 | `20da5156527a24f9784da4b32a9d49436191a65e129a745707215eb3902becad` | `d5ef669171b0e71d81e8f36aa20e51f8d9709f3cb965fe5e1a4d71641a5d3875` |
| fstor007 | `709e4468104a28b2be03e16c9d6e51d34a8c82249152ada494a673ccd8924784` | `c526b0e98e8172e2ce84cdef9100153cdcc81f7b029765b6dcca2224674176ab` |

## Environment

- node9900: TCP over loopback, 192 CPU threads, 377 GiB RAM, Linux 5.14.0-687.39.1.el9_8, node stores and work under
  local `/tmp` (xfs), `EFS_FUSE_PREFIX=/data1/efs/deps/libfuse`, Python 3.9.25. A foreign FUSE client of another
  cluster stays mounted on the host; 52 group start and end records show no foreign `efsd`.
- fstor007: RDMA on `mlx5_0` (firmware 28.43.3608; TCP carries setup), stores under local `/tmp` (xfs, 446 GB),
  `EFS_FUSE_PREFIX=/tmp/efs-merge117-fuse`, Python 3.9.25; 8 group start and end records show no foreign `efsd`.
- All members of a cluster run on one host (3, 5, 6 or 9 as each group says). Buffered I/O and product defaults unless a
  harness sets otherwise; `K106_QUOTA=16G`; quotas and fixture sizes are each harness's own.

## Reproduction

Prerequisites: FUSE, a libfuse prefix, Python 3.9, gcc, `ior` at `$HOME/efs-tools/ior-4.0.0/bin/ior`; for RDMA an HCA.
Commands, ceilings and group definitions are the `candidate_groups.tsv` of commit `dade73e1d`.

```bash
A=$HOME/efs-artifacts/s6-20261124
SCREENDIR=$HOME/.screen screen -dmS s6-tcp bash -c "EFS_FUSE_PREFIX=/data1/efs/deps/libfuse BRANCH=claude/s6-phase2-wave126 bash $A/dry_run_host.sh tcp dade73e1d3e7b06b8ed4c944ab03a60b16904897 $HOME/efs-base-6ede10a1e.tar.gz $A/driver.patch.gz $A > $A/tcp-script.out 2>&1"
```

RDMA: the same on fstor007 with `rdma`, screen `s6-rdma`, `RDMA_DEV=mlx5_0 RDMA_IP=172.16.4.127` and its FUSE prefix.
The table, from copies of both attempt directories, with that commit's `scripts/`:

```bash
python3 scripts/candidate_run.py --combine tcp rdma
```

Pass check: `<host>.rc` reads `DRIVER-RC 0` and no row is FAIL. Cleanup: delete `/tmp/efs-s6-{src,faults,run,tmp}` on
each host once the evidence is read. Raw output (not in Git): `~/efs-artifacts/s6-20261124/{tcp,rdma}` on the shared
home, each with `SHA256SUMS` (verified after the copy used here; sha256 of the two sums files: TCP
`a15d5049f410d14ad893d128f564c596fd1fc008716bea6ec6d1c6175dce5120`, RDMA
`36b7fa3567afad2d9d1ac63ac82453b8308c29f84f248fbce101fe3d773025fa`).

Those trees were deleted on node9900 and fstor007 Nov 27, 10:16Z to 10:18Z, with `/tmp/efs-s6-linuxtest` (stores,
source and build trees and test scratch are not kept). Text files of the run trees that had no identical copy under
`~/efs-artifacts/`, among them daemon logs over the 50 MB copy limit, and the two native-mismatch files of the test
scratch are gzipped in `~/efs-artifacts/s6-20261124/pruned-logs-20261127/` (`SHA256SUMS` `6155b81a…`, verified;
`ORIGINALS.sha256` `df75d1f0…`, each `.gz` read back against it; `PRUNED.txt` lists what was removed). Paths under
`/tmp/efs-s6-*` on this page name where a file was.

Two earlier starts are not combined (`{tcp,rdma}-try1`, `-try2`): the first failed on host setup (store on the NFS
home, no fault daemon in SRC, build identity, FUSE prefix), the second was stopped to add leftover cleanup and ceilings
and the K106 quota from measured times.

## Groups

**node9900 (tcp)**, `DRIVER-RC 1 2026-11-26 09:51:16`

| group | verdict | wall s | note |
| --- | --- | ---: | --- |
| Ha | PASS | 8 |  |
| Hb | PASS | 6 |  |
| Hc | PASS | 47 |  |
| He | PASS | 9 |  |
| Hd | PASS | 67 |  |
| K125 | PASS | 155 |  |
| PN | PASS | 185 |  |
| RH | PASS | 32 |  |
| SC | PASS | 106 |  |
| E3 | PASS | 417 |  |
| RN | PASS | 22 |  |
| SANA | PASS | 578 |  |
| SANT | PASS | 776 |  |
| Hh | PASS | 100 |  |
| Hi | PASS | 30 |  |
| G | FAIL | 958 | rc 1 |
| K111 | PASS | 984 |  |
| ML | PASS | 42 |  |
| K106 | FAIL | 1125 | a FAIL line: 'VERDICT K106 FAIL 25 of 30' |
| LF | PASS | 26 |  |
| Q6T | PASS | 3098 |  |
| Hg | FAIL | 3731 | TIMEOUT after 3720 s |
| OT | FAIL | 4330 | TIMEOUT after 4320 s |
| Q3T | PASS | 4746 |  |
| Q9T | PASS | 3122 |  |
| DC | FAIL | 7200 | TIMEOUT after 7200 s |

**fstor007 (rdma)**, `DRIVER-RC 1 2026-11-26 05:11:48`

| group | verdict | wall s | note |
| --- | --- | ---: | --- |
| Q6R | PASS | 2704 |  |
| OR | FAIL | 4450 | timeout, k41-packer-placement rep 2 rc 1 |
| Q3R | FAIL | 5284 | rc 1 |
| Q9R | PASS | 2697 |  |

## Causes of the failures

| group | what failed | whose |
| --- | --- | --- |
| `G` (TCP) | 2 of 867 tests failed: `test_settings_listing` (the driver exported `EFS_TRANSPORT`, so a setting read as set by the environment) and `test_candidate_run` (its stub tests were disturbed inside the driver's own run). No row names either test, so `G` fails no row in this table | driver; fixed in `1a89596e3` |
| `K106` (TCP) | `test_k106_halt_fsync_live.py` passed 25 of 30 | row K106, reopened Nov 26 |
| `Hg` (TCP, K017) | the workload was refused by the 1 GiB member quota from t=3104 s; the 3720 s timeout is secondary | fixture or product not decided; one rerun with 6 GiB and a space series owed |
| `OT` (TCP) | the 4320 s batch ceiling: 92 repetitions exited 0, 8 did not run; the 23 rows naming `OT` read FAIL, no repetition failed | driver ceiling and the batch-wide verdict; both changed on the branch |
| `DC` (TCP, K002) | driver: ceiling below the script's minimum wall time, 0 of 26 targets finished, no target failed | driver; `DC` now runs the targets in parallel, attempt owed |
| `OR` (RDMA) | cut at 4450 s; 71 repetitions finished, one failed: `k41-packer-placement` repetition 2 (no failed placement probe in its one batch). The 18 rows naming `OR` read FAIL; transport shown for 4 of 72 repetition logs | test flake or ring without the node, not separated |
| `Q3R` (RDMA, K147) | `d4-progress` failed on the drain (index pending); K147's own invariant held: 0 create errors, no ENOSPC. 26 of 27 gates passed and no other row fails | gate criterion, [K173](../k/K173.md) |

## Rows

| verdict | rows |
| --- | ---: |
| FAIL | 29 |
| PASS | 101 |
| NOTRUN | 7 |

### FAIL rows

| row | cause | failing checks, as the driver wrote them |
| --- | --- | --- |
| K001 | `OT`: batch ceiling, no repetition failed | tcp: OT TIMEOUT after 4320 s |
| K002 | driver: ceiling below the script's minimum wall time, 0 of 26 targets finished, no target failed | tcp: DC TIMEOUT after 7200 s |
| K005 | `OT`: batch ceiling, no repetition failed. `OR`: no repetition of this row failed; the batch failed on `k41-packer-placement` repetition 2; transport shown for 4 of 72 repetitions | tcp: OT TIMEOUT after 4320 s<br>rdma: OR timeout, k41-packer-placement rep 2 rc 1 |
| K006 | `OT`: batch ceiling, no repetition failed. `OR`: no repetition of this row failed; the batch failed on `k41-packer-placement` repetition 2; transport shown for 4 of 72 repetitions | tcp: OT TIMEOUT after 4320 s<br>rdma: OR timeout, k41-packer-placement rep 2 rc 1 |
| K013 | `OT`: batch ceiling, no repetition failed | tcp: OT TIMEOUT after 4320 s |
| K014 | `OT`: batch ceiling, no repetition failed. `OR`: no repetition of this row failed; the batch failed on `k41-packer-placement` repetition 2; transport shown for 4 of 72 repetitions | tcp: OT TIMEOUT after 4320 s<br>rdma: OR timeout, k41-packer-placement rep 2 rc 1 |
| K015 | `OT`: batch ceiling, no repetition failed. `OR`: no repetition of this row failed; the batch failed on `k41-packer-placement` repetition 2; transport shown for 4 of 72 repetitions | tcp: OT TIMEOUT after 4320 s<br>rdma: OR timeout, k41-packer-placement rep 2 rc 1 |
| K016 | `OT`: batch ceiling, no repetition failed | tcp: OT TIMEOUT after 4320 s |
| K017 | workload refused by quota from t=3104 s; the TIMEOUT is secondary | tcp: Hg TIMEOUT after 3720 s |
| K019 | `OT`: batch ceiling, no repetition failed | tcp: OT TIMEOUT after 4320 s |
| K029 | `OT`: batch ceiling, no repetition failed. `OR`: no repetition of this row failed; the batch failed on `k41-packer-placement` repetition 2; transport shown for 4 of 72 repetitions | tcp: OT TIMEOUT after 4320 s<br>rdma: OR timeout, k41-packer-placement rep 2 rc 1 |
| K031 | `OR`: `k41-packer-placement` repetition 2, which answers this row, failed; transport shown for 4 of 72 repetitions | rdma: OR timeout, k41-packer-placement rep 2 rc 1 |
| K034 | `OT`: batch ceiling, no repetition failed. `OR`: no repetition of this row failed; the batch failed on `k41-packer-placement` repetition 2; transport shown for 4 of 72 repetitions | tcp: OT TIMEOUT after 4320 s<br>rdma: OR timeout, k41-packer-placement rep 2 rc 1 |
| K035 | `OT`: batch ceiling, no repetition failed. `OR`: no repetition of this row failed; the batch failed on `k41-packer-placement` repetition 2; transport shown for 4 of 72 repetitions | tcp: OT TIMEOUT after 4320 s<br>rdma: OR timeout, k41-packer-placement rep 2 rc 1 |
| K036 | `OT`: batch ceiling, no repetition failed. `OR`: no repetition of this row failed; the batch failed on `k41-packer-placement` repetition 2; transport shown for 4 of 72 repetitions | tcp: OT TIMEOUT after 4320 s<br>rdma: OR timeout, k41-packer-placement rep 2 rc 1 |
| K037 | `OT`: batch ceiling, no repetition failed. `OR`: no repetition of this row failed; the batch failed on `k41-packer-placement` repetition 2; transport shown for 4 of 72 repetitions | tcp: OT TIMEOUT after 4320 s<br>rdma: OR timeout, k41-packer-placement rep 2 rc 1 |
| K039 | `OT`: batch ceiling, no repetition failed. `OR`: no repetition of this row failed; the batch failed on `k41-packer-placement` repetition 2; transport shown for 4 of 72 repetitions | tcp: OT TIMEOUT after 4320 s<br>rdma: OR timeout, k41-packer-placement rep 2 rc 1 |
| K041 | `OT`: batch ceiling, no repetition failed. `OR`: `k41-packer-placement` repetition 2, which answers this row, failed; transport shown for 4 of 72 repetitions | tcp: OT TIMEOUT after 4320 s<br>rdma: OR timeout, k41-packer-placement rep 2 rc 1 |
| K042 | `OR`: no repetition of this row failed; the batch failed on `k41-packer-placement` repetition 2; transport shown for 4 of 72 repetitions | rdma: OR timeout, k41-packer-placement rep 2 rc 1 |
| K043 | `OT`: batch ceiling, no repetition failed. `OR`: no repetition of this row failed; the batch failed on `k41-packer-placement` repetition 2; transport shown for 4 of 72 repetitions | tcp: OT TIMEOUT after 4320 s<br>rdma: OR timeout, k41-packer-placement rep 2 rc 1 |
| K048 | `OT`: batch ceiling, no repetition failed. `OR`: no repetition of this row failed; the batch failed on `k41-packer-placement` repetition 2; transport shown for 4 of 72 repetitions | tcp: OT TIMEOUT after 4320 s<br>rdma: OR timeout, k41-packer-placement rep 2 rc 1 |
| K050 | `OT`: batch ceiling, no repetition failed. `OR`: no repetition of this row failed; the batch failed on `k41-packer-placement` repetition 2; transport shown for 4 of 72 repetitions | tcp: OT TIMEOUT after 4320 s<br>rdma: OR timeout, k41-packer-placement rep 2 rc 1 |
| K102 | `OT`: batch ceiling, no repetition failed (its own did not run) | tcp: OT TIMEOUT after 4320 s |
| K106 | 25 of 30 runs passed | tcp: K106 a FAIL line: 'VERDICT K106 FAIL 25 of 30' |
| K110 | `OT`: batch ceiling, no repetition failed | tcp: OT TIMEOUT after 4320 s |
| K112 | `OT`: batch ceiling, no repetition failed. `OR`: no repetition of this row failed; the batch failed on `k41-packer-placement` repetition 2; transport shown for 4 of 72 repetitions | tcp: OT TIMEOUT after 4320 s<br>rdma: OR timeout, k41-packer-placement rep 2 rc 1 |
| K146 | `OT`: batch ceiling, no repetition failed. `OR`: no repetition of this row failed; the batch failed on `k41-packer-placement` repetition 2; transport shown for 4 of 72 repetitions | tcp: OT TIMEOUT after 4320 s<br>rdma: OR timeout, k41-packer-placement rep 2 rc 1 |
| K147 | `d4-progress` failed on the drain (index pending); K147's own invariant held: 0 create errors, no ENOSPC | rdma: Q3R gate d4-progress FAIL |
| K148 | `OT`: batch ceiling, no repetition failed | tcp: OT TIMEOUT after 4320 s |

### PASS rows

A row can read PASS while each attempt alone reads NOTRUN (K044, K169): its TCP checks passed on node9900 and its RDMA
checks on fstor007, and `--combine` takes each check from the host that ran it.

K004, K011, K012, K018, K020, K021, K028, K033, K038, K040, K044, K045, K046, K047, K049, K054, K055, K061, K062, K063, K064, K066, K069, K070, K072, K074, K075, K079, K080, K081, K082, K083, K084, K085, K086, K087, K089, K090, K091, K093, K094, K095, K096, K097, K098, K099, K100, K101, K103, K104, K107, K111, K114, K115, K116, K117, K118, K119, K120, K121, K122, K123, K124, K125, K126, K127, K128, K130, K131, K132, K133, K134, K135, K136, K137, K138, K139, K140, K142, K143, K144, K145, K149, K150, K152, K153, K154, K155, K156, K157, K159, K160, K161, K162, K163, K164, K165, K166, K167, K168, K169.

### NOTRUN rows

K022, K088, K092, K105, K108, K109, K113. Each row's reason is in the attempts' `results.tsv`.

K022, K108, K109 and K113: only on the skipped groups. K092 and K105: the plan has no command that asserts them.
K088: a plan defect, correction owed: it names `test_k88_chunk_hints`, a helper binary that
`test_k88_chunk_hints_live.py` runs, as a test of its own, so the `make test` result never lists it.

## What the later rules would read (informational)

The branch has since changed batch rows to per-repetition verdicts. Replaying tonight's `OT` and `OR` logs under those
rules (not the table above): `OT` 92 repetitions ran and 8 did not (`k102-removed-inode` x3, `owed-harnesses` x5),
22 rows PASS and K102 NOTRUN. `OR` 71 of 80: K041 and K031 FAIL (`k41-packer-placement` repetition 2); K005, K006,
K014, K015, K029, K034, K035, K036, K037, K039, K042, K043, K048, K050, K112 and K146 NOTRUN (cut, or transport not
shown: the proof fix is newer than this run).

## Limitations

- Found by the review's replay (Nov 26): gate `soak` of `Q3R` ran on TCP in this RDMA cell. No plan row asks that gate;
  the [driver page](candidate-run-driver-20261124.md) has the stricter transport proof written since.
- One run per group; one host per transport; every cluster on one host.
- In this driver a batch (`OT`, `OR`) verdict is applied to every row that names the batch.
- RDMA in the `Q` cells is shown only as "the device was named and exists" (`host_env`); in `OR` by a member start line
  in 4 of 72 repetition logs. The fix (`a75aca9b3`) has not run on a host.
- Thin margins: `E3` 417 s against a 475 s ceiling; `Hg` needs 3,600 s of load under a 3,720 s ceiling (the rerun below
  took 3,720 s).
- `k41-packer-placement` repetition 2 asserted on one batch missing the stopped node; the surviving log cannot separate a
  test flake (about 1 % by the placement rule) from a ring without that node.

## Remaining gates

- Group `DC` alone with the new command (node9900; addendum below).
- K017: the rerun's cell and reclaim series are ruled (addendum below); the row's Invariant text is the coordinator's.
- A second attempt of `OT` and `OR` in its own table.
- `SK`, `SR`, `SIT`, `SIR` on the frozen candidate.

## Addendum Nov 27: K017 rerun with a 6 GiB quota

**K017 cell of this rerun: PASS, criterion changed Nov 27 after the run** (below). Harness: PASS under the criterion it
ran with. **Reclaim series: no finding, under a rule changed after the run.** Under the
[rule fixed before the run](candidate-run-driver-20261124.md) (Nov 26) the series read **PRODUCT, still climbing**
(+0.14 GB per 30 min on each member). The coordinator, whose rule it was, replaced it on Nov 27, after seeing this
series: it read a rise of more than 10 % as a finding whatever the tree did, while the live data of this workload grows
for the whole run (tree +28 % over the last 30 min), so garbage that merely follows live data read as a finding. Under the
[new rule](candidate-run-driver-20261124.md) the series is not a finding. Garbage stayed at most 0.599 GB per member
against the 4.1 GB bound and no write was refused on quota. The dry run's table above is unchanged.

- **Where and what:** node9900, `EFS_FAULTS=1` tree of the dry run (`efsd` `d5ef6691…`, `efs-fuse` `43ba48a3…`,
  `efs-mgmt` `e6c2b280…`, the same hashes as the dry run's identity file), `c1_one_host.py` `12f815b4…` and
  `space_series.py` `915609ca…` from `e84822659`. Command: the one-time script
  `after_dry_run.sh` (since deleted; `git show e84822659:scripts/evidence/s6/after_dry_run.sh`):
  a 150 s smoke (PASS; the four smoke checks passed), then `c1_one_host.py --seconds 3600 --work W`.
- **Run:** started 03:52:52Z, verdict written 04:54:52Z (3,720 s wall), `VERDICT K17 PASS`.
- **The row's criteria** ([K017](../k/K017.md)): `publish-stalled` 0 lines and `flush-meta` 0 lines in both mount logs
  and all three member logs; `errors=0`, `mismatch=0`, `verified_bad=0` on both clients; cross-check
  `missing_not_deleted_by_B=0` (of 7,656 files A lost) and `reappeared=0` (the one-host harness computes the
  cross-check itself, there is no separate script rc); `pub-stale` refusals per member: **n1 67** (`why=authority` 40,
  `why=image-base` 27, all `epoch=0`), n2 0, n3 0. The row asked for no `pub-stale` refusal, which this run does not meet.
  By 10 min from the start the 67 were 13, 10, 12, 15, 9, 8 (`image-base` 11, 6, 2, 5, 2, 1).
  `n3.log` is 211 MB, over the 50 MB copy limit: counted on the host (`/tmp/efs-s6-run/hg-rerun/long/k17/n3.log`,
  sha256 `7a1000ad…`), not in the shared-home copy `hg-rerun/`; since the cleanup it is
  `pruned-logs-20261127/hg-rerun/long/k17/n3.log.gz`. Of its 2.75 million lines, 1.37 million are `telemetry: overflow=`
  lines, 778,000 `rename guard attempt` begin and done, 375,000 `opid-receipt: replay`; in `n1.log` (362,000 lines)
  half are `telemetry: overflow=` lines too.
- **Criterion changed Nov 27, after the run** (coordinator, the row's Owed item): no limit on `pub-stale`, which is the
  member's designed STALE answer to a record whose truncate epoch or full-image base is out of date (the client backs
  off, pulls again, replays and republishes under a new publication id). Instead every refusal must converge, shown by
  none of `publish-stalled`, `flush-meta`, `report-stuck`, `report-no-progress`, `report-loop` in any mount or member
  log, with `errors=0` on both clients and a clean cross-check. This run, counted over the five full logs after the run:
  **0, 0, 0, 0, 0**; the rest as above. So the cell is **PASS**. The harness of this run counted the first two only,
  before the unmounts. **Known gap:** nothing ties one refusal to the final result of its publication (the server line
  has no publication id; the client writes no line for success after STALE). Client A's mount log holds 64
  `report-stale` lines (B's none) against the 67 server refusals; they carry counts and times (`chunks`, `runs`,
  `committed`, `replayed`, `retained`, `pull_ms`, `replay_ms`), no id. `report-sync-fail` and `report-slot-timeout`,
  of the same client family but not in the criterion when this was counted, are 0 in all five logs. Later on Nov 27 the
  coordinator accepted this PASS and added both to the criterion; with them the counts stay 0.
- **Garbage per member**, GB, min / median / max (`data_bytes` minus half the tree bytes):

| minutes | samples | member 1 | member 2 | member 3 |
| --- | ---: | --- | --- | --- |
| 0-10 | 17 | 0.138 / 0.273 / 0.314 | 0.139 / 0.273 / 0.314 | 0.139 / 0.273 / 0.315 |
| 10-20 | 16 | 0.287 / 0.349 / 0.410 | 0.287 / 0.349 / 0.410 | 0.287 / 0.349 / 0.411 |
| 20-30 | 16 | 0.361 / 0.418 / 0.472 | 0.361 / 0.418 / 0.472 | 0.361 / 0.419 / 0.472 |
| 30-40 | 15 | 0.414 / 0.464 / 0.493 | 0.414 / 0.464 / 0.494 | 0.414 / 0.464 / 0.494 |
| 40-50 | 14 | 0.470 / 0.518 / 0.570 | 0.470 / 0.518 / 0.570 | 0.470 / 0.518 / 0.570 |
| 50-60 | 14 | 0.509 / 0.560 / 0.599 | 0.508 / 0.560 / 0.594 | 0.508 / 0.560 / 0.594 |

- **Against the live data** (member 1, single samples at 551, 1139, 1753, 2395 and 3059 s): garbage 0.31, 0.36, 0.46,
  0.48, 0.52 GB while the tree grew 0.94, 1.16, 1.42, 1.57, 1.89 GB; garbage over the member's half of the tree went
  0.66, 0.62, 0.64, 0.61, 0.56. Whether garbage levels off once the tree stops growing is **not shown** by this run.
- **The last 30 min** (medians per 10 min; ratio = garbage over the member's half of the tree):

| minutes | tree GB | garbage GB, member 1 / 2 / 3 | ratio, member 1 / 2 / 3 |
| --- | ---: | --- | --- |
| 30-40 | 1.588 | 0.464 / 0.464 / 0.464 | 0.581 / 0.581 / 0.581 |
| 40-50 | 1.733 | 0.518 / 0.518 / 0.518 | 0.595 / 0.595 / 0.595 |
| 50-60 | 1.881 | 0.560 / 0.560 / 0.560 | 0.586 / 0.586 / 0.586 |
| fitted change over the 30 min | +0.478 (+28 %) | +0.140 / +0.140 / +0.139 (+27 %) | -0.003 / -0.004 / -0.004 (under 1 %) |

- **Replay:** the changed `space_series.py` reads this run's `space.tsv` (sha256 `be352f01…`, kept as the test fixture
  [k17_space_20261127.tsv](../../../tests/k17_space_20261127.tsv)) as FIXTURE and exits 0; the version of commit
  `342469220` (Nov 26 rule) read it as PRODUCT. Under the second measure and the coverage rule added later on Nov 27
  ([driver page](candidate-run-driver-20261124.md)) it still reads FIXTURE; it has 43 samples per member in the last
  30 min, 3 above the new minimum of 40.
- **Limitations:** one run; the sampler walks the whole tree through mount A for every sample (17 samples in the first
  10 min, 14 in the last: the walk grew to about 13 s of each cycle), so it adds load that grows over the run.
- **Raw output** (not in Git): `~/efs-artifacts/s6-20261124/hg-rerun/`, `SHA256SUMS` verified, its own sha256
  `e3ddb77f22cb74d68ab48f4c5b97007450192239cf2f9df471591e5c447ba863`.

## Addendum Nov 27: group `DC` alone

**`DC` check: PASS, 26 of 26 targets** (group wall 7,224.5 s under its 7,500 s ceiling; copy verified). `apply` and
`declaration` ran 7,200 s each, the other 24 targets 1,200 to 1,212 s. Row K002 in this attempt reads NOTRUN: its `Q`
cells were skipped.

- **Where and what:** node9900 (192 CPUs, gcc 11.5.0, ASan and UBSan build), source `/tmp/efs-s6-src` of
  `dade73e1d` (`scripts/decoder_check.py` `d6ef4e09…`), driver and groups file of `e84822659`, run by the one-time
  `after_dry_run.sh` (`git show e84822659:scripts/evidence/s6/after_dry_run.sh`, sha256 `a4fb972e…`). Command, from its
  `DC` step: `candidate_run.py --transport tcp --groups DC --skip Q3T,Q6T,Q9T --src /tmp/efs-s6-src --faults
  /tmp/efs-s6-faults --sha dade73e1d… --dir /tmp/efs-s6-run/dc`; the group runs `decoder_check.py --jobs 26 --out
  DIR/decoder`. Plan hash differs from the dry run's, so it is not combined with the table below.
- **Time:** 04:54:56Z to 06:55:20Z. Host line: no `efsd` at start or end, load 4.4 then 2.0.
- **Copy:** done by 06:55:22Z, 1.25 s after the driver's last write (06:55:20.79Z to 06:55:22.04Z): 393,955,661 bytes,
  60 files, from local disk to the NFS home without `decoder/build`, then both `SHA256SUMS` files checked and `du`.
  Three times that, with a floor of 60 s (coordinator), gives the current groups file's `copy_s` of 60 s; one
  measurement, with the source in page cache.
- **Log sizes (a finding for a later cleanup, no fuzzer failure):** `apply/run.log` 390,781,454 bytes, 4,388,306
  lines, all but 7 of them `raft-host: recovery-mark …` refusals (3,785,562 `invalid argument`, 602,737 `object not
  live`). `declaration/run.log` 3,005,327 bytes, 23,336 `handler: refused declaration of protocol …` lines. `apply`
  reports 11,264,126,544 cases.
- **Beside it:** the logs carry no timestamps, so a rate per target over 05:12Z to 05:45Z cannot be read. `sar` on the
  host, 10 min means of busy CPU: 3.4 % (05:00-05:10Z), 5.1 %, 3.5 % (to 05:30Z), 1.4 % (to 05:40Z), then about 1.1 %;
  it does not say whose processes. This session's own activity there during the run: reads of logs (13 MB about
  06:00Z, small ones 06:19Z to 06:55Z), file copies to the NFS home about 06:19Z and 06:31:35Z to 06:32:47Z, a few
  listings of a 300 MB archive on the NFS home at 06:54Z.
- **Raw output** (not in Git): `~/efs-artifacts/s6-20261124/dc-only/`; `SHA256SUMS` sha256 `81684fbc…`,
  `decoder/SHA256SUMS` `b9236412…`, `decoder/summary.json` `bb348bfe…`, `decoder/apply/run.log` `845cddf0…`.

## Combined table (`--combine`, verbatim)

Candidate `dade73e1d3e7b06b8ed4c944ab03a60b16904897`

| row | verdict | attempts |
| --- | --- | --- |
| K001 | FAIL | node9900 tcp: FAIL; fstor007-mgmt rdma: NOTRUN |
| K002 | FAIL | node9900 tcp: FAIL; fstor007-mgmt rdma: NOTRUN |
| K004 | PASS | node9900 tcp: NOTRUN; fstor007-mgmt rdma: NOTRUN |
| K005 | FAIL | node9900 tcp: FAIL; fstor007-mgmt rdma: FAIL |
| K006 | FAIL | node9900 tcp: FAIL; fstor007-mgmt rdma: FAIL |
| K011 | PASS | node9900 tcp: NOTRUN; fstor007-mgmt rdma: NOTRUN |
| K012 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K013 | FAIL | node9900 tcp: FAIL; fstor007-mgmt rdma: NOTRUN |
| K014 | FAIL | node9900 tcp: FAIL; fstor007-mgmt rdma: FAIL |
| K015 | FAIL | node9900 tcp: FAIL; fstor007-mgmt rdma: FAIL |
| K016 | FAIL | node9900 tcp: FAIL; fstor007-mgmt rdma: NOTRUN |
| K017 | FAIL | node9900 tcp: FAIL; fstor007-mgmt rdma: NOTRUN |
| K018 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K019 | FAIL | node9900 tcp: FAIL; fstor007-mgmt rdma: NOTRUN |
| K020 | PASS | node9900 tcp: NOTRUN; fstor007-mgmt rdma: NOTRUN |
| K021 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K022 | NOTRUN | node9900 tcp: NOTRUN; fstor007-mgmt rdma: NOTRUN |
| K028 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K029 | FAIL | node9900 tcp: FAIL; fstor007-mgmt rdma: FAIL |
| K031 | FAIL | node9900 tcp: NOTRUN; fstor007-mgmt rdma: FAIL |
| K033 | PASS | node9900 tcp: NOTRUN; fstor007-mgmt rdma: NOTRUN |
| K034 | FAIL | node9900 tcp: FAIL; fstor007-mgmt rdma: FAIL |
| K035 | FAIL | node9900 tcp: FAIL; fstor007-mgmt rdma: FAIL |
| K036 | FAIL | node9900 tcp: FAIL; fstor007-mgmt rdma: FAIL |
| K037 | FAIL | node9900 tcp: FAIL; fstor007-mgmt rdma: FAIL |
| K038 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K039 | FAIL | node9900 tcp: FAIL; fstor007-mgmt rdma: FAIL |
| K040 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K041 | FAIL | node9900 tcp: FAIL; fstor007-mgmt rdma: FAIL |
| K042 | FAIL | node9900 tcp: NOTRUN; fstor007-mgmt rdma: FAIL |
| K043 | FAIL | node9900 tcp: FAIL; fstor007-mgmt rdma: FAIL |
| K044 | PASS | node9900 tcp: NOTRUN; fstor007-mgmt rdma: NOTRUN |
| K045 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K046 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K047 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K048 | FAIL | node9900 tcp: FAIL; fstor007-mgmt rdma: FAIL |
| K049 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K050 | FAIL | node9900 tcp: FAIL; fstor007-mgmt rdma: FAIL |
| K054 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K055 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K061 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K062 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K063 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K064 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K066 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K069 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K070 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K072 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K074 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K075 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K079 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K080 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K081 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K082 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K083 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K084 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K085 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K086 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K087 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K088 | NOTRUN | node9900 tcp: NOTRUN; fstor007-mgmt rdma: NOTRUN |
| K089 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K090 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K091 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K092 | NOTRUN | node9900 tcp: NOTRUN; fstor007-mgmt rdma: NOTRUN |
| K093 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K094 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K095 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K096 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K097 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K098 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K099 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K100 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K101 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K102 | FAIL | node9900 tcp: FAIL; fstor007-mgmt rdma: NOTRUN |
| K103 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K104 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K105 | NOTRUN | node9900 tcp: NOTRUN; fstor007-mgmt rdma: NOTRUN |
| K106 | FAIL | node9900 tcp: FAIL; fstor007-mgmt rdma: NOTRUN |
| K107 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K108 | NOTRUN | node9900 tcp: NOTRUN; fstor007-mgmt rdma: NOTRUN |
| K109 | NOTRUN | node9900 tcp: NOTRUN; fstor007-mgmt rdma: NOTRUN |
| K110 | FAIL | node9900 tcp: FAIL; fstor007-mgmt rdma: NOTRUN |
| K111 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K112 | FAIL | node9900 tcp: FAIL; fstor007-mgmt rdma: FAIL |
| K113 | NOTRUN | node9900 tcp: NOTRUN; fstor007-mgmt rdma: NOTRUN |
| K114 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K115 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K116 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K117 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K118 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K119 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K120 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K121 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K122 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K123 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K124 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K125 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K126 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K127 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K128 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K130 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K131 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K132 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K133 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K134 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K135 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K136 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K137 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K138 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K139 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K140 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K142 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K143 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K144 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K145 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K146 | FAIL | node9900 tcp: FAIL; fstor007-mgmt rdma: FAIL |
| K147 | FAIL | node9900 tcp: NOTRUN; fstor007-mgmt rdma: FAIL |
| K148 | FAIL | node9900 tcp: FAIL; fstor007-mgmt rdma: NOTRUN |
| K149 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K150 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K152 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K153 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K154 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K155 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K156 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K157 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K159 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K160 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K161 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K162 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K163 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K164 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K165 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K166 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K167 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K168 | PASS | node9900 tcp: PASS; fstor007-mgmt rdma: NOTRUN |
| K169 | PASS | node9900 tcp: NOTRUN; fstor007-mgmt rdma: NOTRUN |
