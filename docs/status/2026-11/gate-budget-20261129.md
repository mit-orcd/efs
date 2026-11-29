# Merge gate: room, and two unit tests over 5 s under load (2026-11-29)

Purpose: before-data and a proposal for the merge gate (waves 155 to 158). Release gate: every merge into devel.
Verdict: **analysis only. Nothing is changed in the gate, the product or a test; no budget row is touched.**
Reproduction of the over-limit run: **PASS** (1 whole gate).
Proposed runner change (three heavy writers run alone) in gate position: **PASS** for the two targets, 2.0 and
2.3 s, no new over-limit command (1 whole gate). It frees only 7 s of budget; 70 s needs rows lowered (ruling).
Sanitizers: **NOTRUN** (no product file changed). RDMA tests: **NOTRUN** (they fail in the private namespaces used here).

## Source, environment, method

- Tested source: devel `0f0a1c05b`, built with `make -j24 test-bins` against `$HOME/efs-deps/libfuse`.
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

For the later gates the only change is the scratch tree's runner (below).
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

## `raft-mkfs`

20 of 20 sequential trials formed 3 members in 2.1 to 2.95 s. With one request to each member every 20 ms during
formation, 4 of 10 trials had requests that waited 20.0 s and returned -29 although formation succeeded
(`server_raft_host_mkfs` in `src/server/raft_host.c` polls only `host_formation_ready` and never rechecks that the
cluster has formed). The 8 calls of 3 gate tests took at most 0.46 s. It is a product race, worth about 0 s in a
typical gate.

## Limits

One host, one gate per variant. The namespace gate of devel reported FAIL 18, NOTRUN 3, OVERBUDGET 12 (RDMA,
process-discovery and valgrind tests among the failures; causes not investigated), so it is a timing sample, not a
verdict. Savings inside long tests were estimated by reading them, not measured. Nothing ran on a gate host.
