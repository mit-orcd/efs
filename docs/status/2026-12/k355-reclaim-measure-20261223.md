# K355 reclaim measurement, 2026-12-23: cost of deleting fragments at 4 and 14 stores

- Row: [K355](../k/K355.md) (reclaim cost grows with store count). Related: K356 (deleter count).
- Purpose: measure whether space freed by `ftruncate()` and `unlink()` returns more slowly as a member gets more stores, and whether more deleters help.
- Verdict: **truncate: the reclaim grows with store count** (journal and pending zero at 40 s at 4 stores, 55 s at 14; the df end of 42 and 77 to 79 s adds the tail). **Unlink: no store-count growth at the zero point**, and no deleter effect (see the end-point section). **Unlink: no difference shown** for more deleters (both arms overlap). **Overwrite: NOTRUN** (owed). **128-inode residual after the drain: unexplained, open.**

## Tested build and environment

- Source: devel commit `01879b30a`. Base build `01879b30a-build-01879b30a-k355`, 4 deleters per member. Private build `01879b30a-plus-deleter-per-store-build-01879b30a-k355-d1`, one deleter per store (14 at 14 stores), used only for the deleter-count arms. The private build is not committed.
- RDMA mlx5_0, transport segmented-v1, 12 writers, nosuid mount.
- Mount host fcstor005 (mount_root `/tmp/efs/mounts/<RUN>`). Members fcstor007, fcstor008, fcstor012 (10.1.223.61, .62, .66, port 9301). Stores `/data1/NN/k355-<RUN>` on XFS; 4 or 14 stores per member.
- Holds: tracker. Members on performance holds, mount host on a cluster hold. All released after the last arm.
- Scripts: [`scripts/evidence/k355/`](../../../scripts/evidence/k355/README.md). Raw output (sampler CSVs, driver output, per-call `calls.csv`) is not committed.

## End point: journal and pending bytes at zero, against df (all kept arms)

The drain was first ended by df inodes and bytes staying flat for 10 s. A second end point is the time after the calls when every member's journal records and pending bytes are both 0 for good (`gc.csv`, field `reclaim_pending_bytes` and `journal_records`). That is the point where efsd has given the space back. Per arm, seconds after the calls ended:

| arm | stores | pending and journal zero, s (members) | df flat, s (members) | efsd CPU to the zero point, s (members) |
|---|---|---|---|---|
| unlink 1 GiB x 96, base (4 deleters) | 4 | 17.6 to 19.7 (18 members, 6 arms) | 20.0 to 47.5 | 12.2 to 13.7 |
| unlink 1 GiB x 96, base (4 deleters) | 14 | 17.8 to 20.6 (9 members, 3 arms) | 42.8 to 48.4 | 12.2 to 13.6 |
| unlink 1 GiB x 96, 14 deleters | 14 | 18.1 to 20.3 (9 members, 3 arms) | 43.9 to 46.8 | 12.2 to 13.6 |
| truncate 1 GiB x 96, base (4 deleters) | 4 | 39.3 to 41.3 | 40.2 to 43.7 | 46.5 to 58.4 |
| truncate 1 GiB x 96, base (4 deleters) | 14 | 53.8 to 55.9 | 76.8 to 77.1 | 101 to 109 |
| unlink 1 GiB x 24, base (4) | 14 | 5.7 to 7.5 (9 members, 3 arms) | 6.1 to 59.8 | 2.8 to 3.3 |
| unlink 1 GiB x 24, 14 deleters | 14 | 6.2 to 6.7 (9 members, 3 arms) | 6.4 to 32.5 | 2.8 to 3.3 |

(The CPU column is ticks divided by 100, taking USER_HZ as 100. The kill-9 arm is left out of the CPU figures: its counters restart at the SIGKILL. The 14-store base and 14-deleter unlink rows use the same three arms each as in the drain table above.)

Reading:

- **The 20 against 46 s spread is gone at the zero point.** For 4-store unlink, the zero point falls within 17.6 to 19.7 s in all six arms; the df end falls between 20 and 47 s. The df end is the spread, not the efsd reclaim.
- **Unlink does not scale with store count at the zero point.** 4 stores and 14 stores both reach zero at about 18 to 20 s. The gap between 4 and 14 stores is in the df tail only. Not shown here: any K355 growth for unlink of 1 GiB files.
- **Truncate does scale at the zero point.** 4 stores reach zero at 39 to 41 s; 14 stores at 54 to 56 s (about 35 per cent more). The df end adds 0 to 2 s at 4 stores and about 21 to 23 s at 14 stores. So the 42 and 77 to 79 s figures overstate the reclaim time: the reclaim is 40 and 55 s.
- **The processor time is real and mostly before the zero point.** Truncate CPU to the zero point is 46 to 58 s at 4 stores and 101 to 109 s at 14 stores; the df tail adds about 1 s of CPU. For unlink, CPU to the zero point is the same in every arm.
- **Deleter count at the zero point:** 14 deleters do not move it (small: 6.2 to 6.7 s against 5.7 to 7.5 s; large: 18.1 to 20.3 s against 17.6 to 19.9 s at 14 stores). Consistent with: more deleters do not shorten the efsd reclaim in these arms.
- **The 30 s grid is not shown.** The df ends do not fall on a common grid. Within one arm, members differ by 0 to 15 s in phase (for example 032217: 9.2, 5.1 and 5.3 s past the calls on the same grid; 023911: 29.6 and 0.5 s past). On one member, across arms, the phase covers the whole 30 s. So no host-wide 30 s grid explains the tails from these data. The xfssyncd period (fs.xfs.xfssyncd_centisecs) was not checked on the hosts here.
- **What "deleted" means.** `reclaim_deleted` counts journal records whose inode delete returned EFS_OK (`src/server/reclaim.c`, around line 730): every unlink for that inode succeeded. Directory fsync is deferred to retirement (`retire_some`), so "deleted" is not directory-durable.
- **Free space at the zero point** (df bytes, per member, from the sampler): 1 GiB x 96 unlink at 4 stores, 50 to 52 GiB freed at the zero point, the same as at the df end. Truncate at 4 stores, 50 to 51 GiB at the zero point; at 14 stores, 50.6 to 51.2 GiB at the zero point and 51.3 to 51.6 GiB at the df end (under 1 GiB more in the tail). Small 24-file arms: 12.0 to 12.9 GiB, the same at both ends. So the space the user sees is given back by the zero point; the df tail adds under 1 GiB.

Proposed run, one line, not started: repeat the 4- and 14-store unlink and truncate arms with the zero point as the end, and record the df end beside it, to test that K355's scaling is at the zero point; it needs the usual host holds.

## Method

1. Fill 96 files of 1 GiB (24 files for the small pairs), then a settle gate: every member's df inodes and bytes unchanged for 10 s.
2. Calls: `unlink` or `ftruncate(0)`, 12 writers, per-call trace.
3. Drain: after the journal reads 0 and pending bytes read 0, wait until df inodes and bytes are flat for 10 s (`flat_wait` in `k355_drive4.py`). Journal-empty alone is not the end: files were still going after it (see below).
4. Analysis: `analyze3.py`, per member, with efsd CPU and disk io from the sampler.

## Results

### Truncate (`ftruncate(0)`, 1 GiB files, 4 deleters)

| stores | drain after calls | efsd CPU per member | disk busy per store |
|---|---|---|---|
| 4 (`r2fix-t1g-*`) | 42 s | 48 to 51 s | 17.9 s |
| 14 (`r2fix-t1g-*`) | 77 to 79 s | 102 to 111 s | 4.8 to 6.4 s |

Freed per member equals the fragment count (about 792.5k at 4 stores, about 801k at 14). An earlier figure of 1.6 s disk per store was wrong and is withdrawn.

### Unlink, deleter count (1 GiB files, 4 stores and 14 stores)

Drain end after calls, s, per member. Base = 4 deleters; per-store = one deleter per store.

| arm | round | drain, s |
|---|---|---|
| 4 stores, base | r1 `r2fix-u1g-s4-d4-021437` | 20.0 to 20.5 |
| 4 stores, base | r2 `r2fix-u1g-s4-d4-032217` | 19.9 (.61), 46.0 (.62), 46.0 (.66) |
| 4 stores, base | r3 `r2fix-u1g-s4-d4-034252` | 46.9 to 47.3 |
| 4 stores, per-store (4) | r1 `r2fix-u1g-s4-d4-022218` | 44.3 to 46.6 |
| 4 stores, per-store (4) | r2 `r2fix-u1g-s4-d4-032654` | 47.1 to 47.5 |
| 4 stores, per-store (4) | r3 `r2fix-u1g-s4-d4-034733` | 19.9 (.61), 46.9 to 47.4 |
| 14 stores, base (4) | r1 `r2fix-u1g-s14-d4-023911` | 42.9 to 43.9 |
| 14 stores, base (4) | r2 `r2fix-u1g-s14-d4-033154` | 44.2 to 44.4 |
| 14 stores, base (4) | r3 `r2fix-u1g-s14-d4-035211` | 48.1 to 48.4 |
| 14 stores, per-store (14) | r1 `r2fix-u1g-s14-d14-024453` | 44.2 to 46.8 |
| 14 stores, per-store (14) | r2 `r2fix-u1g-s14-d14-033755` | 46.5 to 46.8 |
| 14 stores, per-store (14) | r3 `r2fix-u1g-s14-d14-035720` | 45.4 to 46.4 |

The two arms at 4 stores use the same deleter count, and their spread (20 to 47 s) is wider than any gap between arms. At 14 stores the arms overlap (43 to 48 s against 44 to 47 s). **No difference shown.** Within runs, some members drained in 20 s and others in 46 to 47 s (about 37k against 16 to 18k fragments/s); the cause is not known.

Small pairs (14 stores, 24 GiB, [`k355-small-pairs-20261223.txt`](k355-small-pairs-20261223.txt); round-2 summary [`k355-round2-summary-20261223.md`](k355-round2-summary-20261223.md)): base 6.7 / 6.5 / 6.1 s, 7.1 / 6.9 / 6.6 s, and 60 / 60 / 60 s; per-store 28.2 / 28.2 / 28.3 s and 6.4 / 6.5 / 32.6 s. The slow mode (3k to 7k fragments/s) appears in both arms. efsd CPU was 3.1 to 3.5 s per member in every arm. The third per-store pair did not run (launch failure, below).

### Unlink curve (directory size, 4 stores, base, client trace)

Median and p95 per call, ms, from `calls.csv`:

| files in directory | unlinked | median | p95 | thirds of the run |
|---|---|---|---|---|
| 100 | 100 | 25.1 | 25.4 | 25.1 / 25.1 / 25.1 |
| 5,000 | 100 | 30.8 | 31.2 | 30.7 / 30.8 / 31.0 |
| 20,000 | 100 | 61.7 | 62.2 | 61.6 / 61.7 / 61.7 |
| 98,304 | 100 | 59.0 | 69.8 | 58.2 / 58.9 / 59.4 |
| 5,000 | all | 31.2 | 36.6 | 31.7 / 30.6 / 30.7 |
| 20,000 | all | 41.4 | 70.6 | 51.1 / 40.2 / 36.6 |

efsd CPU during the calls (seed): 5,000 all, 7.9 s over 14.0 s; 20,000 all, 53.7 s over 75.0 s. Reading: per-call cost follows the directory size at call time. At 20,000 it falls over the run as the directory empties, so there is no backlog climb in these arms.

Withdrawn: "0.06 ms per call at 100 files" (strace run `r2fix-st4-s4-d4-020321`). It was a total wall time divided by files.

### perf during the truncate drain (`r2fix-t1gperf-s4-d4-041628`)

`perf record -F 499 -g` on the seed for 15 s, starting when the journal first reads above 0. Kernel 56.8%, xfs 13.2%, efsd 16.8%, libc 11.3% of samples. No single efsd symbol dominates; inclusive, `efs_raft_recv_batch` 13.1%, of which `efs_meta_apply_trunc_sweep` 9.4%. One sample covering 15 of the 42 s drain, not a series. The futex, rwsem and `s->lock` contention counts requested for K356 are not taken.

### Journal-empty and the 128-inode step

Pending bytes read 0 about 0.5 s after the last unlink is credited; the journal reads 0 0.5 to 1.6 s later, with df at base. Then a step of 128 to 129 inodes and about 1.2 MiB per member appears 0.7 to 29 s later and stays flat. An earlier reading of "18 to 47 s after journal-empty" was this step, not the bulk of the files.

Source (`src/server/reclaim.c`, `retire_some()`): a journal segment is dropped only when every record in it is checkpointed and deleted; `deleted` is set only when the unlink returned EFS_OK; roots are synced before the drop. Nothing is held in memory once the journal reads 0.

Kill test (`r2fix-kill9-s4-d4-042436`): member .62 was SIGKILLed at journal-empty and restarted with its original argv. Its counters restarted at 0. Its residual (128 inodes, 0.6 MiB) did not change, and it freed 792,801 fragments (peers 792,803 and 792,804).

Store01 after the drain had 52 files and 15 directories against 44 and 14 at base (dircount runs); stores 02 to 04 were at base (4 files, 6 directories). That accounts for about 9 inodes, not 128. **Open:** a file-list diff before and after the drain on one member settles it.

### Small pairs, deleter count: "not shown", and the slow mode (kept logs, no new run)

Deleter count, 14 stores, 24 files of 1 GiB (drain end after calls, s, members .61 / .62 / .66):
base (4 deleters) 6.7 / 6.5 / 6.1, 7.1 / 6.9 / 6.6, 60 / 60 / 60; one deleter per store (14) 28.2 / 28.2 / 28.3, 6.4 / 6.5 / 32.6.
**Not shown:** the deleter count does not explain the spread, because both arms contain fast and slow drains.

What separates a fast drain from a slow one (sampler CSVs and `gc.csv` of the five completed small arms):

- **The slow time comes after the journal empties.** In every arm, reclaim_deleted reaches 24 and pending bytes reach 0 at about 6 to 8 s, including the 60 s arm (`r2fix-sA-s14-d4-053457`: 7.5 s). The df inode count then keeps falling until +28 s or +60 s, and it ends at the same inode total (about 200,000 per member) in every arm.
- **Calls are not the slow part.** The 24 calls ended 0.1 to 0.4 s after they started, in all arms.
- **Not CPU.** efsd CPU ticks in the drain window are 318 to 362 in every arm, fast or slow (about 3.2 to 3.6 s at USER_HZ 100). The slow drains do not do more work.
- **Not disk.** Summed io_ms in the window is 72 to 327 ms per member in every arm. The disks are idle in both modes.
- **Members stop together** in four of five arms (all three within 0.6 s). In `r2fix-sB-s14-d14-053251` member .66 took 32.5 s and the other two 6.5 s, so a slow member can be alone in an arm.
- **Cache.** Each arm is the same sequence (fill about 31 s, settle, calls, drain) on fresh stores, so every arm is warm after the fill. The logs cannot show a cold-cache case.
- **Tracker load and other host activity** are not in the kept logs. Not answered.

Reading: the slow tail is waiting, not work. Its length (about 28 s and 60 s) matches no constant found in the source. The nearest 30 s bounds are the heartbeat down time `EFS_HB_DOWN_MS` (`src/server/cluster.c`), the peer connection idle time `EFS_PEER_CONN_IDLE_MS` (`src/server/peer_pool.c`), and `HOST_PROGRESS_WAIT_CAP_US` (`src/server/raft_host.c`); 60 s is the packer minimum age (`src/server/packer.c`). None is shown to apply to the reclaim tail. Next step, not run: find what the tail waits on (for example a per-second trace of the member's threads in the wait state during a slow arm), which needs a host and a run.

Truncate is a different case: at 14 stores its drain used more CPU (102 to 111 s per member against 48 to 51 s at 4), so the truncate growth with store count is work, not this tail.

### Launch failures (not yet a product defect)

- `r2fix-u1g-s4-d4-020453`: seed up; both joiners wrote no log.
- `r2fix-u1g-s4-d4-022218`: first attempt "members not ready"; retry succeeded.
- `r2fix-u1g-s4-d4-025036`: the seed (fcstor007) ended at 08:01:49Z with no shutdown line, when the cleanup closed its screen (SIGHUP). Joiner .66 started at 08:02:05.678Z and asked 10.1.223.61:9301, which got no answer; it retried every 10 s until stopped. The retry's seed command never wrote its log (`m0.log` still held the first attempt's lines), so the retry seed did not start. The retry reused the first attempt's stores; joiner .62 logged "recovery uncertain (unclean stop after boot=1)" and COMMIT returned EIO until verified recovery. A retry must not reuse the stores of a failed attempt.
- `r2fix-sA-s14-d4-051453` and `r2fix-sB-s14-d14-053847`: seed screen dead or absent, no log. Hand starts of the same command worked. Cause not found.

### Membership flaps

Joiners logged "node N unresponsive, marked down for 30s" 1 to 2 times per run (for example `r2fix-u1g-s4-d4-022218`: member .62 at 07:37:52Z and member .66 at 07:37:58Z). Not analysed further here.

## Open

- The 128-inode step: file-list diff on one member, 4 stores.
- Overwrite: NOTRUN. Needs a freed-fragment counter in the member.
- Deleter count (K356): no difference shown. The source reading (one `s->lock` per fragment in `gc_account_removed`; shared parent directories in `gc_dead_ancestors`) is not measured. The futex and rwsem perf sample under a 14-deleter drain is not taken.
- Why some members drain in 20 s and others in 46 s: not explained.
- 98,304 all-unlinked per-call trace: not run.

## Scripts (full paths)

- `scripts/evidence/k355/analyze2.py`
- `scripts/evidence/k355/analyze3.py`
- `scripts/evidence/k355/curve_calls.py`
- `scripts/evidence/k355/curve_cpu.py`
- `scripts/evidence/k355/dircount.sh`
- `scripts/evidence/k355/journal_vs_files.py`
- `scripts/evidence/k355/k355_drive4.py`
- `scripts/evidence/k355/k355_drive6.py`
- `scripts/evidence/k355/killwatch.sh`
- `scripts/evidence/k355/member.sh`
- `scripts/evidence/k355/member_sample2.sh`
- `scripts/evidence/k355/perfwatch.sh`
- `scripts/evidence/k355/residual.py`
- `scripts/evidence/k355/run_curve.sh`
- `scripts/evidence/k355/run_round2_v4.sh`
- `scripts/evidence/k355/run_small.sh`

## Stores left on the hosts

Not deleted. From `results/inventory/INVENTORY_v2.txt`: fcstor007 59 runs (466 store dirs, 226,772 MiB), fcstor008 60 runs (467 dirs, 214,231 MiB), fcstor012 58 runs (452 dirs, 214,250 MiB); about 640 GiB under `/data1/NN/k355-*`. Deletion needs the user's yes.
