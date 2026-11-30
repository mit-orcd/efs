# Merge gate: room, and two unit tests over 5 s under load (2026-11-29)

Purpose: before-data, a proposal and the released changes for the merge gate (waves 155 to 158). Release gate:
every merge into devel.

Verdict of the released changes, seven whole gates in private namespaces on fcstor007 ([results](#measured-released-changes)):

| Criterion | Verdict |
|---|---|
| Lower budgeted total, no row touched | **PASS** (modelled): 1679 to 1604 s of 1750; 1614 s if the RDMA commands that did not run here stay alone |
| `read_proof_shutdown` and `opid_admission` pass in the second lane | **PASS**, 3 of 3 full-change gates; the RDMA hardware tests beside them: **NOTRUN** |
| No command over its limit in 3 of 3 gates | **FAIL**. Every gate of both trees has the same 10 namespace over-limit commands. Change gate 5 had 3 more, among them `query_delta` DIRS 5.4 s and `test_kv_lsm` 5.1 s; devel was over for those two in 0 of 3 |
| Running the three writers alone stops those two overruns | **Not shown**: 3 gates per tree here; with the same-day analysis gates (devel `0f0a1c05b`), over in 1 of 5 gates with that change and 1 of 4 devel gates |
| `posix_expiry` readiness waits, outside the namespaces | **PASS**, 3 of 3 |
| Whole gates | **FAIL**: 18 failures, the same set in devel and in the change (one devel gate had a 19th, [K144](../k/K144.md)) |

Analysis (before the release): reproduction of the over-limit run **PASS** (1 whole gate); three heavy writers alone
**PASS** for the two targets in that one gate. Sanitizers: **NOTRUN** (no product file changed). RDMA tests:
**NOTRUN** (they fail in the private namespaces used here). Gate hosts: **NOTRUN**.

## Released changes (rulings of the same day)

| Change | Commit | Budgeted total |
|---|---|---|
| Three heavy writers run alone; `leak_gate`, `storage_root_inventory`, `make_test_recipe` pooled | `ff55cb928` (tested as `10688edce`) | 1679 to 1672 s |
| Second lane in the exclusive phase | `d97634949` (tested as `3ab637dc0`) | 1672 to **1604 s** of 1750 |
| `posix_expiry`: readiness waits for two `sleep(3)` | `970435378` (tested as `ed0c0e597`) | unchanged (row untouched) |

No budget row, limit, test assertion or product file changes. The gates ran before the branch was rebased onto devel
`5ec369398`, which added documents, the graph and one evidence script; outside `graphify-out` the rebased tree differs
from the tested one only by those and by this work's page and evidence scripts. After these seven gates the branch
merged devel `0908af396` with three review fixes; that tree has [its own gate](#merged-tree-with-the-review-fixes).

**Second lane.** Commands in neither list still run alone, first. Then `read_proof_shutdown` and `opid_admission` run
one after the other (`LANE`) beside the series of the `BESIDE` list: the RDMA binaries and harnesses, the six
shutdown tests not in `LANE` that were exclusive, `bench_latency`, `bench_lookup_walk`, `bench_published`,
`session_latch_tsan`, `direct_read_fork_oracle`. The list names each command and every alternative is anchored at the
command's start, so a new test, or a command that only mentions one of these paths, starts alone. Kept
alone: process discovery (`client_processes`, `server_processes`, `cluster_stop`); prefill and fault clocks
(`pack_dup_candidate`, `w166_authority`, `report_stepdown`, `stop_progress`); the three writers; timing assertions
(`stage_evict_lru`, `make_test_summary_runner`, `bench_profile` with a 0.15 s deadline case); `bench_cli` (it timed
out in the pool, commit `6a8a95bab`). The two series declare 70 and 68 s, so the model counts 70.
`scripts/refit_test_budgets.py` does not model the lane and reads 68 s higher.
Remaining risk: `shutdown_stuck_worker` and `shutdown_blocked_io` pick a port and release it before their daemon
binds, while the lane's clusters pick ports; a collision is possible, as it is in the pool.

**Readiness waits.** With `--expiry`, `start()` of `tests/live/gc_reclamation.py` polls `efs-mgmt status` until every
group has a leader and every member has reported to that node (a first start waits only for the join and
`raft-mkfs` that follow it); the member rejoin waits the same way. Every other mode keeps its `sleep(3)`: **NOTRUN**.

## Measured: released changes

Devel `587e15d2c` against the branch at `ed0c0e597`, same host, same namespaces, order of gates: change, devel,
devel, change, change, devel, change. Gate 1 held the first change only; the lane and readiness-wait files were
copied into the change tree during gate 2, which ran devel. So gates 4, 5 and 7 are the full change. On the host `compare.sh` ran gates 1 to 6 and a one-off script, not kept in
the repository, chained gate 7; the committed `compare.sh` runs all seven.

| Gate (s, limit 5) | Tree | `query_delta` DIRS | `test_kv_lsm` | Wall | FAIL | Over-limit beyond the common 10 |
|---|---|---|---|---|---|---|
| 1 | first change only | 1.9 | 2.2 | 1129 | 18 | none |
| 2 | devel | 2.0 | 2.2 | 1132 | 18 | none |
| 3 | devel | 2.2 | 2.3 | 1116 | 19 | none |
| 4 | change | 1.9 | 2.2 | 1106 | 18 | none |
| 5 | change | **5.4** | **5.1** | 1103 | 18 | `query_delta` DIRS, `test_kv_lsm`, `k96_status_slots_live` 11.2 of 10 |
| 6 | devel | 4.2 | 3.6 | 1138 | 18 | `append_transaction` 5.5, `snap_import_pump` 5.4 |
| 7 | change | 2.0 | 2.6 | 1102 | 18 | none |

- The common 10: `bench_profile`, `d39_model` shards 0 to 2, `own_run_lanes`, `runtime_exe_identity`,
  `server_processes`, `soak_deep_phase_only`, `txn_retire` (10.0 to 12.3 of 10), `valgrind_verdict`.
- Wall median: devel 1132 s, change 1103 s (3 gates each).
- `query_sort_peak_negative`: devel 3.9, 4.2, 3.8; change 3.0, 3.3, 3.3 s. `query_subtree_negative`: devel 3.8,
  4.1, 3.4; change 2.8, 3.3, 3.4 s. Still near the limit in every gate: `memory_rule` 4.8 to 4.9 s, both trees.
- Alone, 3 runs per tree, the eight commands whose pool position changes differ by at most 0.1 s; `query_delta`
  DIRS 1.84 to 1.90 s, `test_kv_lsm` 1.97 to 1.98 s.

**Second lane** (seconds, 3 gates per tree; devel runs both tests alone):

| Command | Budget | Devel in gate | Change in gate | Alone, devel / change |
|---|---|---|---|---|
| `read_proof_shutdown` | 45 | 24.1 24.5 26.3 | 24.3 25.8 **26.3** | 26.40 26.16 26.03 / 27.35 26.23 26.45 |
| `opid_admission` | 25 | 17.0 17.0 17.0 | 17.0 17.0 **17.0** | 17.03 x3 / 17.03 x3 |
| `shutdown_blocked_io` (beside) | 15 | 11.3 11.3 11.3 | 11.3 11.3 11.3 | not run |
| `shutdown_stuck_worker` (beside) | 10 | 6.7 6.7 6.7 | 6.7 6.7 6.7 | not run |
| `bench_published` (beside) | 10 | 4.2 4.3 5.4 | 3.3 4.4 4.8 | not run |

Every other command of the lane's neighbour list passed 3 of 3 change gates, except these ten, which did **NOTRUN**
as real tests in either tree: `test_rdma_xprt` and `test_rdma_segmented` (7 modes) fail at once without the device,
`rdma_memcheck` and `qualify_rdma_live` report NOTRUN. With those ten back in the alone series the model gives
1614 s. Each assertion's own deadline was not timed separately; the table gives whole-test time against the budget.

**Readiness waits.** The namespaces run tests as root, so `posix_expiry --private` fails at its authorization check,
before any restart, in all seven gates. The flow was therefore run directly (ports 18510 to 18513, `--no-posix`,
`expiry-run.sh`), 3 runs per tree after the gates: devel 110.87, 111.11, 110.73 s; change 99.90, 102.10, 101.96 s
(medians 110.87 and 101.96, -8.9 s). All six passed and left no mount; the change runs logged 3 restart waits and 3
rejoin waits each. One earlier direct run of the change (115.1 s, passed) ran beside gate 2. The row (145 s) is
unchanged. `test_qualify_driver` and `test_gate_rounds_cancel` read the changed file and fail in the gates on both
trees; both passed on both trees in a network namespace without the process namespace (`slicers.sh`). The ten other
tests that read it passed in every gate.

**What the stall in gate 5 was, and what it corrects.** Samples every 2 s while the two tests ran:

| Window | `md0` write | write await, `sda` / `sdb` | `query_delta` DIRS |
|---|---|---|---|
| Change gate 4, +818 s | 91 MB/s, 5,599 writes/s | 0.11 / 0.09 ms | 1.9 s |
| Change gate 5, +815 s | 20 MB/s, 1,629 writes/s | **5.19** / 0.07 ms | 5.4 s |
| Devel gate 6, +819 s | 40 MB/s, 440 writes/s | **17.32** / 0.70 ms | 4.2 s |

- A stall does not need a large write burst: in gate 5, with the three writers out of the pool, the mirror member
  `sda` answered 5 ms late at 20 MB/s while `sdb` answered at once, and `md0` waited for it. The write burst of the
  section below is one trigger at most. The earlier gate with the two victims alone also shows `sda` slower (36.7
  against 5.0 ms); other slow samples show both members equal. Over whole gates each member has only 1 to 6 samples
  above 2 ms, `sda` up to 17.3 ms, `sdb` up to 9.0 ms.
- Why `sda` is slow at those moments: **NOTRUN** (drive health needs root). Whether the gate host `fstor007` behaves
  the same: **NOTRUN** (no samples there).
- The sampled per-case writer list is partial (processes under 2 s are missed), so it does not rule a writer in or out.

**Found beside this work, on devel.** Gate 3 (devel `587e15d2c`): `test_e3_catchup.py 4`, round 2. After a SIGTERM
restart returning member 1 served `r2/w2-00000` with the right length (47,831 bytes) and different, non-zero bytes
from offset 0, 0.46 s into the probe, while its applied index (17,417) was behind the leader's (17,449). In POSIX
terms: `read()` of an acknowledged file returned success with wrong bytes. 1 of 7 gates. This is the case row
[K144](../k/K144.md) waits for. Log `dev/gate-3/fail-853.log`, sha256
`24c9e15427bef25eff0c3a8ad4376de5df61a8978237e485c8e037fb7b12b412`; the cluster's stores were deleted by the gate
script's cleanup, so the log is all that remains; `compare.sh` now keeps each gate's temporary tree.

Raw output: `~/efs-artifacts/gate-budget-release-20261129/` on ORCD (324 files; sha256 of `SHA256SUMS`
`11575db070304f06cee490d03f6cfd5b5454dd3efeee417003d761c5c5ca9a95`). Its `final/` directory holds the report scripts and outputs cited here; they replace the
`report-*` files and report scripts at its root (the root disk report lists the gate runner as a writer, which is
counter accumulation, not its own writes). Not kept: built trees and the stores of the direct expiry runs. Build identity (sha256 prefixes): `efsd` devel `695146ab`, change `179925a7`; `efs-fuse` devel
`0c1d0bf1`, change `11441e88` (full values in `identity.txt` there). Tree transfer: base archive `6ede10a1e` plus
`git diff --binary`; the change diff `full.diff.gz` is sha256 `fd89638a`.

## Merged tree with the review fixes

Verdict: lane **PASS** (1 whole gate); whole gate **FAIL** with the same 18 failing and 10 over-limit commands as the
change tree above. Tested `0d87172ed` (devel `0908af396` merged, three review fixes) plus `687b14765` (the
`compare.sh` change), same host and namespace method. Fixes: anchored lane patterns; a failing and a timed-out lane
command and the anchoring in the runner self-test (it fails against the unanchored runner and against a runner that
drops lane results); `serving()` refuses a status with zero groups.

| Item | Result |
|---|---|
| Budgeted total (recipe check) | **1608** of 1750 s; devel `0908af396` alone 1683 |
| Gate | 944 commands, FAIL 18, NOTRUN 3, 10 over limit, 1106 s |
| `read_proof_shutdown`, `opid_admission` (lane) | 25.5 of 45, 17.0 of 25 |
| `shutdown_blocked_io`, `shutdown_stuck_worker`, `bench_published` | 11.3 of 15, 6.7 of 10, 3.9 of 10 |
| `query_delta` DIRS, `test_kv_lsm` | 1.9, 2.1 of 5 |
| Near or over | `txn_retire` 10.1 of 10, `memory_rule` 4.9 of 5, `k96_status_slots_live` 8.5 of 10 |
| Runner self-test in the gate | 6.4 of 10 |
| Direct `posix_expiry` flow (ports 18510 to 18513), 1 run | passed, 102.6 s, 3 restart and 3 rejoin waits |
| `qualify_driver`, `gate_rounds_cancel` in a network namespace | passed |

Raw output: `~/efs-artifacts/gate-budget-merge-20261129/` on ORCD (43 files, with the failed commands' stores; sha256
of `SHA256SUMS` `45fe890b92df42e54cf7127565c964990e33bab2372f9d505e7f7c345ba247eb`). `efsd` `bc14f1ac`, `efs-fuse`
`7641b176`; `merged.diff.gz` against base `6ede10a1e` `344a8505`. RDMA neighbours and gate hosts: **NOTRUN**.

## fstor007 disk samples and the K131 test (wave 162)

Facts only: no test, row or product file changed. Which resource stretches `test_k131_rename_open.py` on fstor007
itself: **NOTRUN**.

### Disk beside a whole gate on fstor007

One gate (wave 162 second run, `0de3a7ab6`, 1046 s), its own `iostat -y -x -d -t 5` log, 209 samples, 112 MB/s mean.
Command windows are replayed from `timings.tsv` (the replayed total equals the gate's 1046 s) and are good to a few
seconds. The members of `md0` are inferred, `/proc/mdstat` was not read: `nvme0n1` and `nvme2n1` are the only other
devices with writes, 9,957 and 9,956 writes/s and 112.1 MB/s each against `md0`'s 9,979 and 112.1.

| Device, write await | Mean | Max | Samples over 1 ms | Over 2 ms | Over 1 ms and 3 times the other |
|---|---|---|---|---|---|
| `md0` | 1.02 | 17.75 | 45 | 21 | |
| `nvme0n1` | 0.33 | 5.82 | 13 | 7 | 0 |
| `nvme2n1` | 0.74 | 10.74 | 38 | 15 | 17 |

**One member answers later on fstor007 too** (`nvme2n1`), less than `sda` did on fcstor007. All 17 one-sided
samples are its: ten between +235 and +295 s (181 to 270 MB/s, 99 to 100 % busy, 1.0 to 2.1 ms against 0.1 to
0.6 ms), 5.77 against 1.86 ms at +355, and six more of at most 1.45 ms. The worst `md0` samples are slow on **both**
members, `nvme2n1` about twice the other. The commands are the longest running at that time, not shown to be the
writers:

| Time | `md0`, `nvme0n1`, `nvme2n1` ms | MB/s | Longest commands running (`tests/test_...`) |
|---|---|---|---|
| +830 | 17.75, 5.82, 10.36 | 55 | `member_limit`, `w125_harness`, `raft_ack_window`, `k114_read_sites_live`, `k206_namespace_live` (19 running) |
| +655 | 16.68, 4.37, 10.74 | 19 | `mount_silent_member`, `k35_fsync_degraded`, `conn_idle_reap`, `k41_packer_placement`, `k33_seed_loss` (10) |
| +835 | 13.94, 5.05, 8.24 | 53 | `member_limit`, `w125_harness`, `raft_ack_window`, `k126_victim`, `k121_unlink_link` (17) |
| +355 | 10.66, 1.86, 5.77 | 10 | `k121_late_entry`, B6 slow, `pump_logging`, `w159_apply_wait`, B geometry full (5) |
| +300 to +325 | 3.3 to 6.6, 1.0 to 2.6, 2.6 to 4.7 | 181 to 231 | `k121_late_entry`, B6 slow, `d4_plateau`, `k22_snapshot_import` (5 or 6) |
| +745 | 5.90, 1.26, 3.45 | 6 | `pack_compact_progress`, `candidate_run`, `k170_open_flush`, `k171_progress`, `pack_select` (73) |

| Command near its limit | Seconds | Window | Samples | MB/s | `md0` write await mean, max ms |
|---|---|---|---|---|---|
| `test_k131_rename_open` | 28.8 | +751 to +780 | 6 | 126 | 0.60, 1.71 |
| `test_k96_status_slots_live` | 10.6 | +527 to +538 | 3 | 188 | 0.89, 1.57 |
| `test_txn_retire` | 6.5 | +839 to +846 | 3 | 50 | 0.60, 1.41 |
| `test_kv_lsm`, `query_delta` DIRS | 4.2, 4.0 | +847 to +852 | 2 | 144 | 1.52, 1.63 |
| `test_memory_rule` | 2.7 | +842 to +845 | 1 | 21 | 0.12, 0.12 |

None of these windows holds a sample over 2 ms; a 5 s average hides shorter stalls. The flush columns read 0 on all
three devices for the whole log, so flush latency cannot be read there. The 17,174 writes/s in the K131 window include
the test's own. The 30.7 s run (first run of wave 162) has no disk log.

### What `test_k131_rename_open.py` waits for

Head `d472c967f` (product sources of devel `bcea02e01`), fcstor007, private network and mount namespaces, the two
drivers run directly, 3 runs each, median wall seconds.

| Part of the test, alone | Seconds |
|---|---|
| Rename driver with one round: 3 members up, 2 mounts, teardown (includes one 0.5 s sleep) | 5.5 |
| Its 500 rounds (11.8 minus 5.5; the driver's own timer 6.8) | 6.3 |
| Unlink driver with one round: cluster, mounts, teardown | 5.0 |
| Its 200 rounds (8.8 minus 5.0): essentially their 200 deliberate 20 ms sleeps, 4.0 s | 3.8 |
| Sum | **20.6** (fstor007 alone: 19.7 to 20.9 s, 3 runs) |

The subtractions are good to about a second: the one-round runs alone varied from 4.9 to 6.1 s.

| Beside | Rename, 500 rounds | Its loop | Unlink, 200 rounds | The two added |
|---|---|---|---|---|
| nothing | 11.8 | 6.8 | 8.8 (8.8 to 12.3) | 20.6 |
| nothing, durability calls no-ops | 9.1 | 5.1 | 11.3 (7.9 to 12.3) | 20.4 |
| 7 loops writing, syncing, renaming 64 KiB files | 27.0 | 20.2 | 11.9 | 38.9 |
| the same, no-ops | 11.8 | 6.6 | 9.8 | 21.6 |
| 2 loops writing and syncing 1 MiB blocks | 111.8 | 104.6 | 21.2 | 133.0 |
| the same, no-ops | 14.4 | 8.3 | 10.7 | 25.1 |
| 16 busy loops | 15.1 | 10.3 | 9.1 | 24.2 |

- **Under disk write load the test waits in its members' durability calls**, mostly in the rename loop. With the calls
  no-ops that loop is 6.6 and 8.3 s instead of 20.2 and 104.6. It stays 1.5 and 3.2 s above the no-op loop alone; the
  control leaves `syncfs` real (a candidate for that rest, not measured). The preload reached the members: a traced run
  counts no `fsync`, `fdatasync` or `sync_file_range` with it, only `syncfs`.
- **CPU load alone also stretches the rename loop**, 6.8 to 10.3 s.
- fstor007 gates take 23.9 to 30.7 s: between the busy-loop case here (24.2) and the small-file case (38.9). My
  namespace gates on fcstor007 took 23.6 to 29.3 s (7 runs).
- The one-round runs move little: medians 4.0 to 6.8 s, highest beside the 1 MiB loops (6.8 and 6.3 against 5.5 and
  5.0). The one-round unlink run exits 1 in some runs with `race-not-exercised`, expected with one round; every full
  run exits 0.

Calls and time per call, counted by a preload library without tracing, rename driver with 500 rounds, 3 further
runs per case, medians, summed over the three members (the time per call is a mean):

| Beside | Loop, s | `raft.log` `fdatasync` calls, µs each | `kv/wal` `fdatasync` calls, µs each | `syncfs` calls, ms each | One member's `raft.log` calls times time per call, s |
|---|---|---|---|---|---|
| nothing | 7.0 | 116,856, 83 | 102,180, 82 | 88, 2.4 | 3.2 |
| 64 KiB file loops | 23.4 | 94,644, 670 | 64,439, 780 | 296, 9.0 | 21.1 |
| 1 MiB block loops | 118.0 | 94,243, 3,606 | 69,575, 3,794 | 1,388, 44.4 | 113 |

- **The rename loop under disk load is as long as one member's `raft.log` syncs one after the other** (21.1 of
  23.4 s, 113 of 118 s). That they run one after the other is an inference from these figures, not read in the code.
  A third of the calls is taken as one member's share (a traced run gave 39,003 to 41,702 per member). About 31,000
  calls per member mean that each 0.1 ms added per call adds about 3 s.
- Per round that is roughly 60 to 80 `raft.log` syncs on each member, for 2 file creations, 2 renames and 2 small
  writes. The opener threads complete about 18,500 opens in the loop, some of them with `O_TRUNC` or `O_CREAT`;
  that they cause most of the syncs is likely, not measured.
- Tracing with `strace` makes the loop 68 to 124 s instead of 6.8, so no time or count from a traced run is used here
  beyond the zero counts and the per-member split.

Phase split on fstor007, to run in a built tree there (the rename driver's printed `seconds` is its loop;
`K126_ROUNDS=1` and `K131_UNLINK_ROUNDS=1` give the other parts):

```bash
time env K131_MODES=rdonly,wronly,trunc,creat K126_ROUNDS=500 python3 scripts/evidence/k185/gate_ports.py scripts/evidence/k126/rename_open.py
```

```bash
time python3 scripts/evidence/k185/gate_ports.py scripts/evidence/k131/unlink_open.py
```

Reproduce: `scripts/evidence/gate-budget/disk-members.py GATEDIR budgets.tsv runner.sh md0 nvme0n1 nvme2n1 NAME...`
(`tests/budgets.tsv` and `scripts/make_test_summary.sh` of the gate's commit; python 3.9, standard library), and
`scripts/evidence/gate-budget/k131-wait.sh W` with `W/tree` built (`make -j24`, then
`make tests/faults/efsd efs-mgmt`), and `scripts/evidence/gate-budget/replay.py`,
`scripts/evidence/gate-budget/nofsync.c` and `scripts/evidence/gate-budget/synccount.c` copied into `W`. The timing
table ran with the script before its sync-count part was added. Binaries: `tests/faults/efsd` `1a93ed46`, `efs-fuse`
`461defc6`, `efs-mgmt` `29f79dd5`; diff against base `6ede10a1e` `75baab7b`. Raw output:
`~/efs-artifacts/gate-budget-k131-20261129/` on ORCD (sha256 of `SHA256SUMS`
`b046c54055d57031512b2ded0ad264ffa5a01f5cbe4c3ab1e40e25a9383d00eb`). The two commands above were run with one round
each on fcstor007; neither on fstor007.

## Source, environment, method

- Tested source of the analysis: devel `0f0a1c05b`, built with `make -j24 test-bins` against `$HOME/efs-deps/libfuse`.
  Model totals are also given for devel `35329a2ce` (16 commits later, 4 new rows). Its `src/kv/kv_snap.c` change adds an overflow refusal only;
  `src/kv/kv_lsm.c` is unchanged.
- Host `fcstor007`: 24 cores, `/tmp` on `md0` (xfs, md RAID1 of two SATA SSDs, MR000480GXBGH).
- Daemon tests and whole gates ran in private user, network, mount and process namespaces: no host port bound,
  no mount visible on the host. The gate hosts do not run this way.
- Before-data: `timings.tsv` and `summary.txt` of `~/efs-artifacts/merge-wave15[5678]*` on ORCD (read only).
- Raw output: `~/efs-artifacts/gate-budget-20261129/` on ORCD, with `SHA256SUMS`
  (sha256 of that file: `27fd6096f526b31d1966e525432ca8122c5d4142e7b14293b1688ca9e37d33b9`).

Reproduce (all scripts are in `scripts/evidence/gate-budget/`; put them in a work directory `W` beside a built
tree `W/tree`; each script's header names its namespace wrapper):

| Step | Command |
|---|---|
| Rank, trend, near-limit rows, tail list, refit list | `scripts/evidence/gate-budget/timings.py tests/budgets.tsv ~/efs-artifacts --cohort cmds.txt --refit refit.tsv`, run in the tree |
| Budget model of exclusive-list options | `scripts/evidence/gate-budget/model.py --refit refit.tsv`, run at the repository root |
| Neighbours, CPU, fsync load | `scripts/evidence/gate-budget/load-effect.sh`, with `scripts/evidence/gate-budget/replay.py` and `scripts/evidence/gate-budget/nofsync.c` |
| Synthetic disk load | `scripts/evidence/gate-budget/disk-load.sh` |
| Whole gate, sampled | `scripts/evidence/gate-budget/gate-sampled.sh`, then `scripts/evidence/gate-budget/gate-report.py GATEDIR LO HI` |
| tmpfs and pause sizing | `scripts/evidence/gate-budget/options.sh`, with `scripts/evidence/gate-budget/noyield.c` |
| Pause change, writer progress | `scripts/evidence/gate-budget/tomb.py` with 100 runs and 48 loops, in the tree |
| Long tests, timestamped | `scripts/evidence/gate-budget/phases.sh` |
| `raft-mkfs` wait | `scripts/evidence/gate-budget/mkfs_probe.py`, in the tree |
| Released change against devel | `scripts/evidence/gate-budget/compare.sh W` with `W/dev/tree` and `W/new/tree` built and `gate-sampled.sh` in `W` |
| Quiet-host runs of the lane, runner and expiry tests | `scripts/evidence/gate-budget/after.sh W` (uses `scripts/evidence/gate-budget/expiry-run.sh`) |
| Tables of both | `scripts/evidence/gate-budget/compare-report.py W 4` |
| Disk and CPU while the two tests ran | `scripts/evidence/gate-budget/windows-report.py W/dev/gate-2 ...` (every gate directory) |
| Mirror members in a window | `scripts/evidence/gate-budget/stall.py W/new/gate-5 808 822 W/new/gate-4 810 822 W/dev/gate-6 815 825` |
| The two tests that fail only in the process namespace | `scripts/evidence/gate-budget/slicers.sh W` |

For the analysis gates A and B the only change is the scratch tree's runner (below).
Cleanup: `~/bin/edelete --force --delete` of the work directory.

## Gate time

- Wall, waves 155, 156, 157, 157b, 158, 158 second run: fstor007 1022, 1039, 1038, 1041, 1038, 1038 s;
  node9900 (155, 156, 157b, 158) 984, 1005, 1006, 1010 s. Pool of about 830 to 851 s, then 189 to 192 s of
  exclusive commands in series on fstor007.
- Largest wall, fstor007 median seconds / budget / slots: `k136_replica_digest` 246.5/300/2,
  `k121_late_entry` 234.4/320/1, B6 slow 210.4/255/1, `mount_silent_member` 155.6/205/1,
  `e3_catchup 5` 151.6/275/1, `k35_fsync_degraded` 150.8/175/1, `e3_4` 149/250/1, `k33_growth` 123.2/155/2.
- Largest budget times slots: `k136` 600, B6 full 470, `posix_expiry` 435, `report_stepdown` 390 (exclusive).
- Growth is small (largest `e3_4` +6.1 s); 9 commands new since wave 155 add 195 s, 155.6 s of it
  `mount_silent_member`.
- The budgeted total (`tests/test_make_test_recipe.py`) is 1678 s on `0f0a1c05b` and 1679 s on `35329a2ce`,
  limit 1750 s. It is computed from the rows, so a faster test changes it only if its row is lowered.

## Unit tests near their 5 s limit on fstor007

Seconds per gate, in the wave order above. Both offenders are `test-long` rows. Within waves 155 to 158 no steady
rise is shown (the same commit took 5.1 and 5.2 s, then 3.9 and 3.6 s), but their rows record 2.2 and 2.0 s at
waves 60 to 65, when 1.25 times that set the 5 s rows: both have slowed since.

| Command | Seconds |
|---|---|
| `test_kv_lsm` | 3.3 3.4 4.0 3.4 5.2 3.6 |
| `test_query_delta` DIRS | 3.8 3.7 3.4 4.3 5.1 3.9 |
| `test_query_sort_peak_negative` | 2.9 2.9 3.6 3.7 4.4 3.0 |
| `test_kv_lsm_concurrent` (fixed 4 s run) | 4.0 to 4.2 |
| `test_put_retry_budget` (constant) | 3.6 |
| `query_subtree_negative`, `raft_rotate_stall`, `snap_import_pump` | up to 3.9 |

## Cause

The analysis as it stood before the release; the seven gates [above](#measured-released-changes) show that a write
burst is not needed for a stall.

Medians in seconds, `query DIRS` / `kv_lsm`.

| Condition | Runs | Time |
|---|---|---|
| Alone | 10 | 1.77 / 1.96 |
| Alone, `fsync` and `fdatasync` made no-ops | 10 | 1.50 / 1.66 |
| Beside 7 CPU loops | 10 | 1.78 / 1.95 |
| Beside 7 loops of 4 KiB write and `fsync` | 10 | 2.10 / 2.21 |
| Replay of the gate's 122 tail commands, 8 jobs, otherwise quiet host | 10 | 1.98 / 2.23, none over 5 |
| Beside 7 loops writing, syncing, renaming 64 KiB files | 3 | 4.60 / 4.78 (max 4.71 / 4.99) |
| The same, durability calls no-ops | 3 | 1.16 / 1.72 |
| **Whole gate of devel, at +810 s** | 1 | **6.17 / 5.65** (CPU 1.48 / 0.33 s) |

- The time is waiting in the test's own `fsync()` and `sync_file_range()` on `md0`. `query DIRS` makes 11,257
  `fsync` and 7,468 `sync_file_range` calls, `kv_lsm` 1,990 `fsync`. CPU load changes nothing; each command has
  its own `TMPDIR`.
- **The load is a short write burst at the end of the pool.** In the devel gate `md0` was 0 to 13 % busy up to
  +808 s; from +810 to +818 s it wrote 168, 63, 153 and 261 MB/s with up to 100 % busy and write await 1.0, 2.2,
  7.8 ms. Writers in the window (MiB): `raft_rotate_stall` 258, `test_kv_snap_import` 239,
  `test_snap_import_pump` 232, `query_delta` 85 and 47, `sort_peak_negative` 70, `query_disk_io` 70. In the second
  gate the burst (await 52 and 16 ms at +824 and +826 s) fell on other tests, and those ran over.
- The replay of the tail commands did not reproduce it (116 MB/s median, 0.3 ms await). It holds the three large
  writers at positions 77, 79 and 104 of 122 and the two targets at 97 and 98; start times were not recorded, so
  whether they overlapped is unknown. The seven-loop file load was chosen to match the figure, not shown to be the
  gate's load.
- `kv_lsm` also sleeps about 1.35 of its 1.96 s in the 1 ms pause of `efs_kv_lsm_scan_yield`
  (`src/kv/kv_lsm.c`), with or without `fsync`.

## Tried and rejected

- **`sched_yield()` instead of that pause:** `test_kv_lsm` 0.62 s alone (10 runs), but the writer-progress case
  `test_tombstone_work_pages` failed **94 of 100** and, repeated, **98 of 100** beside 48 busy loops; devel's code
  failed **0 of 100** both times. The pause is what lets a writer in. Even as an upper bound it left `kv_lsm` at 2.86 s median beside
  the file load.
- **Fixture on tmpfs:** `query DIRS` 0.78 s loaded (5 runs), but it removes the real `fsync` path, which the
  [T8 ruling](t8-test-disk-cost-20261128.md) refused.

## Gates with a changed exclusive list

One whole gate each, devel `0f0a1c05b`, same host and method; only the scratch tree's runner differs. The same 18
commands failed in all three gates.

| Command (wall s) | Devel | A: two victims alone | B: three writers alone |
|---|---|---|---|
| `query_delta` DIRS | **6.2** | 1.8 | **2.0** |
| `test_kv_lsm` | **5.7** | 1.9 | **2.3** |
| `query_subtree_negative` | 4.4 | **7.5** | 3.0 |
| `query_sort_peak_negative` | 4.3 | **7.5** | 3.1 |
| `raft_rotate_stall` | 4.0 | **5.6** | 2.6 |
| `query_delta` PARENTS=64 | 4.3 | 4.7 | 1.8 |
| `test_append_transaction` | 4.7 | 3.8 | 3.1 |
| `test_kv_lsm_concurrent` (fixed 4 s) | 4.1 | 4.0 | 4.0 |
| `test_kv_snap_import` | 2.4 | 1.9 | 1.8 |
| `test_snap_import_pump` | 2.5 | 1.6 | 1.2 |
| `test_leak_gate` | 2.7 | 2.9 | 2.7 |
| `test_storage_root_inventory` | 2.2 | 2.3 | 2.3 |
| `test_make_test_recipe` | 1.3 | 1.3 | 1.3 |
| OVERBUDGET lines | 12 | 13 | 10 |
| `summary.txt` wall | 1128 | 1120 | 1130 |

A: `EFS_QUERY_DELTA_DIRS=1 ./tests/test_query_delta` and `./tests/test_kv_lsm` added to the exclusive set;
`test_bench_cli`, `test_bench_profile`, `test_leak_gate`, `test_storage_root_inventory`, `test_stage_evict_lru`,
`test_make_test_recipe` removed from it. **A is rejected:** the two targets passed, and
`query_subtree_negative`, `query_sort_peak_negative` and `raft_rotate_stall` went over 5 s. The limit is the load
on the pool, not those two tests.

B: `./tests/test_kv_snap_import`, `./tests/test_snap_import_pump` and `tests/test_raft_rotate_stall.py` added;
`test_leak_gate`, `test_storage_root_inventory`, `test_make_test_recipe` removed. Both targets stayed in the pool.
B's ten OVERBUDGET lines are devel's twelve without the two targets. From +790 to +860 s the samples above
20 MB/s had write await of at most 0.78 ms. Under a 5 s limit and still at 4 s or more: `test_bench_profile` 7.9
(rc 1 in all three), `test_memory_rule` 4.8 (4.8 in all three namespace
gates; 2.7 to 2.9 s in all ten wave runs on the gate hosts), `test_kv_lsm_concurrent` 4.0. One run.

The literal regex change that gives B's exclusive set: replace `|leak|make_test|` with `|make_test_summary|`, drop
`|storage_root_inventory`, add `|test_kv_snap_import$|test_snap_import_pump$|test_raft_rotate_stall`.
`raft_rotate_stall` writes that much by design (it fills and rewrites a live log of about 96 MiB), from reading it.

## Budgeted total of the options

`model.py` on devel `35329a2ce` (today 1679 s, limit 1750 s), rows untouched:

| Change to the runner's exclusive set | Total |
|---|---|
| Two victims in (A without pooling) | 1687 |
| Three writers in | 1685 |
| Three writers in, `leak_gate`, `storage_root_inventory`, `make_test_recipe` out | 1672 |
| The same, the 21 fast RDMA-named commands out too (**unmeasured**) | 1653 |

`test_bench_cli` stays exclusive (it timed out in the pool, commit `6a8a95bab`), `test_stage_evict_lru` too
(asserts a pass under 1 s), and `test_bench_profile` (0.15 s deadline case; over budget and rc 1 in all gates).
RDMA tests are exclusive because they share the device.

The coordinator needs room: two branches in work bring the total to 1709 and about 1747 s (their figures), and no
change may leave less than 30 s. The runner alone cannot free 70 s. What can:

| Option | Total from 1679 | Needs |
|---|---|---|
| B | 1672 (-7) | runner |
| B plus a second lane running `read_proof_shutdown` and `opid_admission` beside the exclusive series | 1602 (-77), **estimate** | runner, recipe model, unmeasured: both assert deadlines |
| B plus the 29 rows of the greedy list | 1609 (-70) | ruling to lower rows |
| B plus 54 rows refit | 1589 (-90) | the same |
| B plus 72 rows refit | 1499 (-180) | also rows whose note cites a slower host |
| The same plus RDMA commands pooled | 1481 (-198) | also a measurement on a gate host with the device |

Refit rule: each `test-long` row to 1.25 times its slowest run of any wave (155 to 158, both gate hosts), 5 s steps,
only downward. No command in the three sampled gates exceeded its refit value. It edits existing rows (the
`read_proof_shutdown` row was lowered that way on Nov 28). Rows of tests that a branch in work changes must be refit
from a run with that branch. The same rule set the two rows that ran over: 2.2 and 2.0 s became 5 s, and the tests
later took up to 5.2 s, so refit only after the runner change, from gates that contain it. `test_report_stepdown` would drop from 65 to 55 s against 71.2 s on intel2.
`model.py --refit` prints every row of the greedy list.

## Time inside long tests (estimates from reading, not measured)

With rows untouched these shorten the wall only, not the budgeted total.

| Test | Change | Test s | Gate wall s |
|---|---|---|---|
| `posix_expiry --private` (3 slots) | the two `sleep(3)` in `tests/live/gc_reclamation.py` become readiness waits | 12 to 18 | 4.5 to 7 |
| `test_k121_late_entry` | hold both kinds together; needs a fault-hook change in `src/server/raft_host.c` | about 110 | about 14 |
| `test_mount_silent_member` | pairs of cases side by side; bound 25 s against 19.1 s measured | about 55 | about 7 |
| `test_k109_stalled_member_unmount` | four drivers side by side | about 25 | about 3 |
| `test_read_proof_shutdown` (exclusive) | three clusters side by side; asserts stop times | 10 to 15 | 10 to 15 |

## `raft-mkfs` during formation (finding, no row yet)

| | |
|---|---|
| Operation | The operator or a test runs `efs-mgmt raft-mkfs <member>`. A management command: no mount exists yet, so no file-system call is involved. |
| Condition | Several requests while the three members form (the probe's storm: one request to each member every 20 ms). |
| Seen | Requests block 20.0 s and print `raft-mkfs rc=-29` (UNFORMED) although the seed logged the formation. 4 of 10 storm trials had at least one. With one request at a time, 20 of 20 trials formed 3 members in 2.1 to 2.95 s. |
| Expected | The request returns when the cluster has formed, with success or an "already formed" answer. POSIX does not govern this command. |
| On disk | Formation completes; no file data is involved. |
| Cause | `server_raft_host_mkfs` in `src/server/raft_host.c` polls only `host_formation_ready`, 100 times 200 ms, and never rechecks that the cluster has formed. |
| In the gate | The 8 calls of 3 gate tests took at most 0.46 s. `tests/live/raft_form.py` retries only -15, so a test that met -29 would fail. |

## Limits

One host. Analysis: one gate per variant. The namespace gate of devel reported FAIL 18, NOTRUN 3, OVERBUDGET 12 (RDMA,
process-discovery and valgrind tests among the failures; causes not investigated), so it is a timing sample, not a
verdict. Savings inside long tests were estimated by reading them, not measured. Nothing ran on a gate host.
