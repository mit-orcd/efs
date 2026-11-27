# ior scaling baseline: 3, 6 and 9 members, TCP on node9900 and RDMA on fstor007 (Task P1, H6)

**Summary: a first baseline of the new harness.** On node9900 (one host, TCP) the median throughput at 3, 6 and 9 members does **not meet D48's rule check** in any of the four categories (the median is higher at each step by more than the run-to-run spread): easy write rises in its medians (532, 603, 692 MiB/s) but the steps are inside the spreads; easy read, hard write and hard read are flat or noisy. D48 itself also requires a client load at which the 3-member cluster is the limit; that **precondition was not met** for hard write, hard read or easy read (sections 4 and 5), so the page records numbers and limits. D48's load precondition ("the client load is fixed across the three sizes and large enough that the 3-member cluster, not the clients, is the limit") is **not shown** for any of the four categories: for easy write at 3 members the device ran at 58 to 63 percent of its fio write ceiling, which does not show that the cluster is the limit. RDMA on fstor007 (section 3a, a different host, 9 counted runs out of 11 attempts) does not meet the rule check either, and two of its hard-write attempts ended in an ior close error (F4, K171); its load precondition is not shown for any category either. The addendum (section 9) shows the RDMA write gap is fstor007's disk (F5) and records a K171 reproduction on current code (1 of 7 RDMA, 0 of 6 TCP) and a new easy-write EAGAIN finding (F6).

- **Purpose and gate:** the ior scaling harness (H6 of the [Stage 2 run map](stage2-run-map-20261122.md)) and a first baseline for D48 [acceptance T4](../decisions.md#d48--alpha-10-cluster-sizes-3-6-and-9-ior-throughput-must-rise-with-the-member-count-user-nov-10).
- **Tested source:** branch `claude/p1-ior-scaling-b4adec` merge `ee69fc295` (devel `5307d5d24` plus this branch's scripts; the product code is devel's, only `scripts/evidence/ior/` differs). One gzipped `git archive` of that commit, built on node9900 with `EFS_FUSE_PREFIX=/data1/efs/deps/libfuse make -j16 efsd efs-fuse efs-mgmt EFS_GIT_ID=ee69fc295a43488db1cd5a9c9caaf99b9116e632 EFS_GIT_DESCRIBE=ee69fc295-p1 EFS_GIT_BRANCH=p1-ior`; `efsd --version`: `ee69fc295-p1 (branch p1-ior, ...)`. Production build, not the fault build. The harness that took the baseline is `94de7a180`.
- **Raw results (outside Git):** `~/efs-artifacts/p1-ior-20261124/` on node9900 (shared home): `base2/` (the baseline, 9 runs), `ctl6/` (mount controls, section 4a), `base/`, `ctl2/` to `ctl4/` and `k170/` (the first harness version, kept, not cited for numbers), `disk_ceiling*.out`; `SHA256SUMS` lists every file (1446 lines, sha256 `81fa45d238d78171377ed55a1c50cbc9ac2a53132fa913a0747bccd6409e2244`, regenerated Nov 25 17:15 after the fstor007 addendum (`fstor007-6ede10a1e/`); an earlier copy from 08:20 is superseded); the RDMA results are in `rdma-fstor007/` (with `rdma-failed/`, and its own `SHA256SUMS`, 311 lines, sha256 `ea4b44a7f0f0f67dfe06211636c10ee20405bacaf470db16e23b7ccaa4d3d85d`).

## 1. Environment and tools

- node9900: 192 CPUs, 376 GiB RAM, RHEL 9, Python 3.9.25, gcc 11.5.0. Members, stores and mounts under `/tmp/efs-p1-work` on `/dev/md0` (1.8 TB, one md device). TCP (`EFS_TRANSPORT=tcp`), buffered I/O (ior POSIX), `--quota 200G` per member, `--discovery-port 0`; layout and packing are the build defaults.
- ior 4.0.0, built as the user under `$HOME/efs-tools/ior-4.0.0/` with MPICH 4.1.1 from `~/anaconda3` (`MPICH_CC=gcc`, gcc 11.5.0) by `scripts/evidence/ior/build_ior.sh`. Tarball `ior-4.0.0.tar.gz` from `https://github.com/hpc/ior/releases/download/4.0.0/ior-4.0.0.tar.gz`, 363141 bytes, **sha256 `510b7d4ad0f287375848121aa5a1f9842db077c1d81ad0dde738e96255298158`**. The release page and API publish no checksum, so the size match and this recorded hash are the check (the coordinator accepted that); pass the hash to the script, which refuses a different file. Installed `ior` sha256 `4c2a1196bef41eb97768ca37f409319cc691939c4fd6a2ca637ecbaa1eae2470`, to compare a rebuild.
- Scripts: `scripts/evidence/ior/ior_scaling.py` (`run`, `summarize`, `selftest`), `scripts/evidence/ior/disk_ceiling.sh`, `scripts/evidence/ior/build_ior.sh`, README `scripts/evidence/ior/README.md`.

## 2. Workload and method (identical for 3, 6 and 9 members)

One run: fresh stores; N members on `127.0.0.1:18900+` (the seed listens, the others `--join`; ready when every member logs `raft-host: formed:`, read from its pipe with a 180 s deadline); **4 mounts** (`scripts/client.sh`, which returns when the mount serves); four concurrent ior jobs, one per mount, 4 tasks each (16 tasks, **4 per mount**: at most 8 per mount until K170 is fixed); the four phases in order; **remount before each read phase** (client caches); unmount; stop. Waits are events, never polls or sleeps; the 1 s sampler tick is a measurement interval.

| category | ior options per job | bytes per run |
|---|---|---|
| easy write / read | `-a POSIX -F -e -i 1 -t 2m -b 2g -w -k` / `-r -k` (file per process, 2 MiB sequential; IO500 ior-easy shape) | 32 GiB |
| hard write / read | `-a POSIX -e -i 1 -t 47008 -b 47008 -s 4000 -w -k` / `-r -k` (shared file per mount, interleaved 47008-byte transfers; IO500 ior-hard shape) | 3 GiB (4 shared files) |

`-C` is not used: on one node ior's task reordering shifts by the tasks per node, onto the task itself, so it would change nothing; the remount is what defeats the client cache. IO500's stonewalling and verify are not used. Why 4 mounts: one mount is the limit (section 4).

- **Throughput of a phase** = total bytes / (last job end - first job start), wall clock including ior start and close, so a **lower bound**; the sum of the jobs' own rates is kept in `result.json` beside it (1.0 to 1.3 times higher; the four jobs overlapped for 60 to 84 percent of the phase wall time, the lowest in the 9-member run 2). Read phases took 3.8 to 4.2 s.
- **A run counts** only if no phase failed, ior printed no `WARNING` or `ERROR` (it did not, in any kept log), every member was alive at the end, every `efsd` stopped with rc 0, the unmounts were clean, **and no other process matching `efsd|efs-fuse|/bin/ior|make_test_summary|sanitizer_check|qualify.py|tsan|asan` outside our work directory was seen at any phase boundary** (all users' processes; the live orcd-mini client mount `/data1/efs/orcd-mini-mnt` is excluded by name and was running throughout). The summary says 9 of 9 runs counted.
- The harness refuses to start with any inherited `EFS_*` variable and records the `efsd` arguments, ior and mpiexec paths and the remount choice in each `result.json`.

Commands (per set, in `screen`, `SCREENDIR=$HOME/.screen`):

```bash
python3 scripts/evidence/ior/ior_scaling.py run --tree TREE --ior $HOME/efs-tools/ior-4.0.0/bin/ior \
  --mpiexec $HOME/anaconda3/bin/mpiexec --work /tmp/efs-p1-work --out OUT --tag tcp --members 3,6,9 \
  --runs 3 --np 16 --mounts 4 --easy-b 2g --hard-s 4000
python3 scripts/evidence/ior/ior_scaling.py summarize --out OUT
bash scripts/evidence/ior/disk_ceiling.sh /tmp/efs-p1-fio 2g          # fio ceiling, idle host; the parent directory (/tmp) must exist
# controls (4a), one command per mount count M in 1, 2, 4:
python3 scripts/evidence/ior/ior_scaling.py run --tree TREE --ior $HOME/efs-tools/ior-4.0.0/bin/ior \
  --mpiexec $HOME/anaconda3/bin/mpiexec --work /tmp/efs-p1-work --out OUT --tag mounts-M --members 3,9 \
  --runs 1 --np 8 --mounts M --easy-b 2g --hard-s 8000
```

Prerequisites: a production build in `TREE` (section 1), ior as in section 1, an idle host; the harness records the load average and checks for other sessions' processes with every run. Cleanup: the harness stops members and mounts and deletes its work tree with `~/bin/edelete`; delete `TREE` and the run directory with `~/bin/edelete --force --delete`. Not 22:00 to 00:00 local (the packer's compaction window); the baseline ran 00:10 to 00:30.

## 3. Baseline (TCP, node9900, Nov 25, 00:10 to 00:30 local, devel code `ee69fc295`)

Median MiB/s, min..max, n=3 runs per cell; **D48 rule check**: the median is higher at each step by more than the larger run-to-run spread of the two cells (spread = max - min).

| category | 3 members | 6 members | 9 members | D48 rule check |
|---|---|---|---|---|
| easy write | 532 (488..536) | 603 (594..684) | 692 (656..759) | **not met**: steps +71 and +89, spreads 48, 90, 103 |
| easy read | 8267 (8100..8732) | 8569 (8343..8585) | 7794 (7780..8652) | **not met**: +302, then -775 |
| hard write | 125 (120..138) | 138 (136..154) | 132 (129..134) | **not met**: +13, -6 |
| hard read | 269 (248..304) | 309 (302..343) | 338 (263..366) | **not met**: +40 and +29, spreads 56, 41, 103 |

Start of each run: loads 0.7 (first run), then 22 to 35 on the load average's 1 minute figure, **all from the previous run of this harness** (the foreign-process check found nothing else), runs at 00:10:37 to 00:25:32; `base2/*/result.json` has `loadavg_before`.

Mean cores busy (of 192) and device traffic during each phase (three-run means; efsd = all members, fuse = the four clients; disk from `/proc/diskstats` of `md0`):

| members | phase | host cores | efsd | efs-fuse | ior | disk write MB/s | disk read MB/s |
|---|---|---|---|---|---|---|---|
| 3 / 6 / 9 | easy write | 14.4 / 16.4 / 17.6 | 8.6 / 9.6 / 9.7 | 1.4 / 2.3 / 3.7 | 0.7 / 0.7 / 0.6 | 1208 / 1396 / 1509 | 0 |
| 3 / 6 / 9 | easy read | 38.8 / 39.4 / 37.7 | 17.9 / 18.1 / 17.3 | 13.4 / 12.9 / 12.1 | 0.3 | 40 / 32 / 19 | 7848 / 8310 / 8096 |
| 3 / 6 / 9 | hard write | 12.6 / 13.3 / 12.6 | 5.6 / 6.4 / 6.2 | 1.9 / 1.8 / 2.0 | 1.8 / 1.7 / 1.3 | 632 / 676 / 616 | 388 / 319 / 489 |
| 3 / 6 / 9 | hard read | 11.6 / 12.5 / 12.4 | 4.5 / 5.1 / 5.1 | 3.9 | 0.1 | 0 to 2 | 2267 / 2214 / 2184 |

Samples: 40 to 57 one-second samples in easy write, 17 to 20 in hard write, 7 to 8 in hard read, **3 to 4 in easy read** (a 4 s phase; its CPU means are coarse). Memory in use 20 to 22 GiB of 376.

## 3a. RDMA baseline (fstor007, Nov 25, 11:06 to 12:20 local, same code and load)

- **Environment:** fstor007 (96 CPUs, 754 GiB, `mlx5_0` InfiniBand PORT_ACTIVE, `/tmp` on one `/dev/md0`), `--rdma-dev mlx5_0`, same binaries (`ee69fc295-p1`, harness `94de7a180`), same load as section 3 (16 tasks over 4 mounts, easy 2 GiB per task, hard 4000 segments), 3 runs per cell. Start load 1.77 (second part 1.74); no efsd, efs-fuse, ior or gate process of another session was seen at any phase boundary. Run-start loads of 30 to 38 are this harness's own previous runs.
- **Reproduction (the harness that took these numbers is commit `94de7a180` in this branch's history; devel's integrated tooling, see [P1 tooling integration](p1-tooling-integration-20261125.md), takes the same flags):** `python3 scripts/evidence/ior/ior_scaling.py run --tree <src> --ior <ior> --mpiexec <mpiexec> --work <dir> --np 16 --mounts 4 --easy-b 2g --hard-s 4000 --rdma-dev mlx5_0 --out rdma --tag rdma --members 3,6,9 --runs 3`; the two dropped cells were rerun with `--resume`. Raw results: `~/efs-artifacts/p1-ior-20261124/rdma-fstor007/` (with `SHA256SUMS`), failed runs in `rdma-failed/`.
- **Attempts:** 3 members 3 of 3 valid; 6 members 3 valid of 4 attempts (`rdma-n6-r1` failed, rerun); 9 members 3 valid of 4 attempts (`rdma-n9-r3` failed, rerun); 9 counted runs of 11 attempts. Each counted run had no ior `WARNING` or `ERROR`, every member alive at the end, every `efsd` stopped with rc 0, clean unmounts, and no foreign process at any phase boundary.
- **Result (median MiB/s, min..max, the 9 counted runs):**

| category | 3 members | 6 members | 9 members | D48 rule check |
|---|---|---|---|---|
| easy write | 121 (112..145) | 123 (110..127) | 126 (111..151) | **not met**: steps +2 and +3, spreads 33, 17, 40 |
| easy read | 3438 (3049..3744) | 3756 (3746..3788) | 3728 (3491..3755) | **not met**: +318 against a spread of 695, then -28 |
| hard write | 43 (37..48) | 42 (40..44) | 44 (36..50) | **not met**: -1 and +2, spreads 11, 4, 14 |
| hard read | 218 (206..246) | 259 (251..265) | 240 (221..255) | **not met**: +41 against 40 (this step passes), then -19 |

- **Load precondition (RDMA):** not shown for any category; easy write is limited by fstor007's disk (section 9), and no mount-count control was taken on fstor007.
- **Dropped first attempts:** `rdma-n6-r1` and `rdma-n9-r3` stopped in hard write with `ERROR: close(27) failed (aiori-POSIX.c:827)` from the job on mount 3 and an MPI abort (F4, K171); the same cells passed on the rerun.
- **Observations, not tuned (F5, closed in section 9):** **the two hosts differ (node9900 against fstor007), so none of this is a transport-only comparison.** RDMA easy write (110 to 150 MiB/s) is about a quarter of TCP's (530 to 690), and RDMA easy read is lower than TCP's too (3.4 to 3.8 against 7.8 to 8.6 GiB/s). Host CPU in the RDMA write phases was 4 to 5 cores (efsd 2.1 to 2.5) and the device wrote 269 to 293 MB/s in easy write, which section 9 shows is fstor007's write ceiling (F5): these RDMA numbers are disk-bound.

## 4. Is the cluster the limit on one host?

**Disk ceilings of the backing directory** (fio, 16 jobs, 2 GiB each, `scripts/evidence/ior/disk_ceiling.sh`; two sets, Nov 24 and Nov 25, `disk_ceiling*.out`): buffered write at 2 MiB 1986 and 1827 MiB/s (2083 and 1916 MB/s), at 47008 bytes 1793 and 2007 MiB/s; `O_DIRECT` write at 2 MiB 1587 and 1616 MiB/s; **`O_DIRECT` read at 2 MiB 12.9 GB/s** (a 2.7 s run). The two sets differ by up to 8 percent.

What the measurements show, and what they do not:

1. **One mount is a limit of its own, and it breaks.** See the mount-count control (4a) and finding F1: 16 easy-write tasks on one mount fail with ENOMEM (K170).
2. **The host is not CPU- or memory-bound.** 12 to 40 of 192 cores busy, 20 to 22 GiB of 376 used.
3. **Easy write is approaching the one-device write ceiling, not at it.** User data rate (MiB/s x 1.0486 = MB/s): 558, 632 and 726 MB/s; the device wrote 1208, 1396 and 1509 MB/s, so write amplification was 2.17, 2.21 and 2.08 (about 2.1 to 2.2, not varying systematically). Against a buffered write ceiling of 1.9 to 2.1 GB/s the device ran at 58 to 63, 67 to 73 and 72 to 79 percent. Easy write was still rising from 3 to 9 members; at this amplification the device would be full at about 0.9 to 1.0 GB/s of user data (arithmetic, not measured: no run reached the ceiling).
4. **Easy read was served from the device at about the user rate, below the device's read ceiling.** Device reads 7.8 to 8.3 GB/s against 8.1 to 9.0 GB/s of user data and a measured `O_DIRECT` read ceiling of 12.9 GB/s (62 to 64 percent). The median is flat and noisy across 3, 6, 9 members; **what limits it was not identified** (client CPU is 12 to 13 cores of efs-fuse, efsd 17 to 18 cores; the page cache is not the explanation this page first gave).
5. **Hard write and hard read are not shown to be cluster-limited.** They are small-operation workloads (about 120 to 340 MiB/s) with every resource far from a limit (efsd 4.5 to 6.4 cores, device write 630 MB/s, read 2.2 GB/s), and in the control below they move with the number of mounts, so the client side limits them at one mount. At 4 mounts and 16 tasks they are flat in the member count; **no load at which the 3-member cluster is the limit was found for these three categories**, and larger loads (more mounts, a second client host) were not tried.
6. The only category with a visible cluster-side trend is easy write, and by the arithmetic of item 3 one device bounds it about 30 percent above the 9-member figure (about 950 against 726 MB/s of user data).

### 4a. Mount-count control

Reviewed harness (`94de7a180`), node9900, Nov 25 10:54 to 11:04, 8 tasks in all (so 8, 4 and 2 tasks per mount), 2 GiB easy files per task, hard 8000 segments, **one run per cell** (indicative: no spread), all six runs valid, no foreign process seen, load average at start 1.3 to 20 (my own previous run). MiB/s, 3 members / 9 members:

| mounts | easy write | easy read | hard write | hard read |
|---|---|---|---|---|
| 1 | 489 / 562 | 5358 / 5265 | 32 / 35 | 100 / 101 |
| 2 | 566 / 709 | 6795 / 6868 | 109 / 95 | 170 / 152 |
| 4 | 534 / 683 | 7369 / 7345 | 193 / 193 | 1188 / 1195 |

- **One mount limits hard write and hard read.** At 3 members hard write goes 32, 109, 193 and hard read 100, 170, 1188 with 1, 2, 4 mounts, and at one mount it is the same at 3 and 9 members (32 vs 35, 100 vs 101): more members buy nothing while the client side limits. At 4 mounts the cluster is **not shown** to be the limit (efsd 7 cores, efs-fuse 2): a fifth and sixth mount were not tried.
- **Easy write depends on the member count once there are two or more mounts**: 566 vs 709 at 2 mounts, 534 vs 683 at 4 (+25 and +28 percent, single runs), while at 3 members more mounts do not help (489, 566, 534): at 3 members the cluster (or the device share it gets) is the limit; at one mount 489 vs 562 (+15 percent). This is the one place in these data where the member count buys throughput.
- **Easy read** rises with the mount count (5.4, 6.8, 7.4 GiB/s) and is equal at 3 and 9 members.
- The hard read at 4 mounts and 8 tasks (about 1190 MiB/s, a few seconds per phase) is **four times** the baseline's hard read at 4 mounts and 16 tasks (269 to 338 MiB/s). I have no explanation (fewer tasks per mount, 8000 instead of 4000 segments, a phase of 2 to 3 seconds); it is why the baseline's hard figures are called "not shown to be limited by the cluster" and not more.

## 5. Per category: does throughput rise with the member count at this load, and what limits it

| category | rises (D48 rule check) | measured limit |
|---|---|---|
| easy write | median rises +13 percent and +15 percent; rule not met (steps inside spreads) | the cluster at 3 members is **not shown** (device at 58 to 63 percent of its fio write ceiling); the one device is approaching its ceiling at 9 members (72 to 79 percent, not reached). The mount-count figures are single runs, direction only. Distinct devices per member are needed to see more. |
| easy read | no (8267, 8569, 7794) | not identified. Served from the device at 62 to 64 percent of its measured `O_DIRECT` read ceiling; client CPU 12 to 13 cores. Not shown to be the cluster. |
| hard write | no (125, 138, 132) | not shown to be cluster-limited: small operations, no resource near a limit; rises 32, 109, 193 MiB/s with 1, 2, 4 mounts at 3 members, equal at 3 and 9 members (4a, single runs, direction only). |
| hard read | no (269, 309, 338; +40 and +29 inside spreads up to 103) | same as hard write. |

## 6. Findings

- **F1 (K170, filed by the coordinator): one efs-fuse mount fails an easy write with ENOMEM at 16 concurrent tasks.** Repro on a production build, 3 members, TCP: `ior_scaling.py run --members 3 --runs 1 --np 16 --mounts 1 --easy-b 512m --hard-s 4000` (first harness version, `ctl2/np16-n3-r1`); easy write stops with `write(...) failed Cannot allocate memory`, client log `dcache-pressure live=211025920 reserved=55443456 backing=234881024 limit=402653184 request=5242880 ... failed=body` and 17 `write-admission-fail entry=write_buf stage=buffer ... rc=-12` lines with about 29.6 s of the caller deadline unused (no `write-pressure-exhausted`), while the members' put counters kept rising. 16 tasks at `-t 1m` and 14 tasks at 2 MiB passed in one run each (`k170/`, during a gate, pass or fail only). The K170 session's own runs on the unfixed tree: 16 tasks failed in 1 of 8 runs, 32 tasks in 1 of 3 (its page `docs/status/2026-11/k170-write-enomem-20261124.md`, on branch `claude/k170-write-enomem`; I did not re-run). A first version of this page said 12 tasks also failed: that run was an invalid ior invocation (`-b 683m` is not a multiple of `-t 2m`) and was retracted.
- **F2: easy write does not meet the rule check on one host** (three medians 532, 603, 692; steps inside the spreads). The rule check needs more than three runs per cell to separate steps of 13 to 15 percent from a spread of 10 to 15 percent, and a device that does not approach its ceiling.
- **F4 (RDMA, open; K171): hard write failed 2 of 11 attempts with ior `close(27) failed`.** Repro: the section 3a command at 6 or 9 members. Known from the kept logs (`rdma-failed/` in the artifacts): both failures are the **same job (mount index 3) in the same phase (hard write)**, at 6 members run 1 and 9 members run 3, at 4 tasks per mount; the other three mounts' jobs finished, and the other 9 RDMA attempts and none of the 9 counted TCP runs failed. ior printed no errno, but the client log of mount 3 names the path, in the same four lines in both runs: `dcache-flush-fail ino=N stage=put rc=-13`, `report-sync-fail ino=N stage=held-unit-flush total_ms=8068 (8024) wait_ms=0 flush_ms=8017 (7783) resolved_stale=0 rc=-13`, `flush-meta stage=report ... report_rc=-13 rc=-13 stalled=0`, `efs-fuse flush-meta: resource busy (efs_rc=-13)`. So the FUSE flush at close (`efs_fuse_flush_ino`) returned EIO (-13 is `EFS_ERR_BUSY`) after the PUT flush of one inode stayed busy for about 8 s inside the held-unit flush. No `write-admission-fail` or `write-pressure-exhausted` line, no `dcache-inode-gone` and no RDMA transport error is logged, and the `dcache-pressure ... failed=body` lines are in the same range as in passing runs. **Assessment:** not K170's signature (admission, rc=-12); a PUT flush that stays BUSY for about 8 s at close, on an RDMA mount. Why the PUT stayed busy (member side, RDMA path, a deadline of about 8 s) is not determined. Next step: repeat the shape with `strace` on the mount 3 job and the client's verbose tracing; not yet run.
- **F5 (RDMA vs TCP write gap, closed by the addendum, section 9): the gap is fstor007's disk.** fstor007's fio ceiling is 225 MiB/s buffered and 290 MiB/s `O_DIRECT` for 2 MiB writes against 1.8 to 2.0 GiB/s on node9900, and the TCP cell there gives easy write 100 MiB/s (RDMA 121). The device wrote 269 to 293 MB/s in the RDMA baseline, which is that ceiling.
- **F3: hard write, hard read and easy read do not meet the rule check**; at this load the cluster is not shown to be the limit, and the limit is not identified (for hard write and hard read the single-run mount control points at the client side; for easy read nothing was identified). Not a regression and not a correctness failure.

## 7. What D48 would need (a question for the user, not a plan)

D48's precondition is a load at which the 3-member cluster is the limit, with members that add real bandwidth. On one host the members share one device, one memory and one set of CPUs, and the clients share them too. **Question for the user:** may the ior scaling acceptance use a shape that is not "several members on one host on private ports" (the Nov 21 ruling), for example the members on one host and the ior mounts on the other over TCP (node9900 and fstor007), with more mounts than tried here, and, for easy write, members on separate devices or hosts (D48's original distinct hosts)? Reads additionally need either data larger than the host's memory or a cache-bypassing read to measure storage. RDMA needs fstor007 (`mlx5_0`); the harness takes `--rdma-dev mlx5_0`.

## 8. Limits and what was not run

- RDMA (3a) ran on fstor007 only, three runs per cell, with no mount control; the RDMA and TCP numbers come from different hosts, and fstor007's disk (225 to 290 MiB/s write) limits its write figures (section 9).
- One host, one disk device; no separate client host; no more than 4 mounts; no run with members on separate devices.
- The mount controls (4a) are one run per cell and have no spread; they show direction only.
- Three runs per cell: the rule check cannot tell a 13 to 15 percent step from noise; more runs were not taken.
- Easy read phases last 4 s (3 to 4 CPU samples); read figures are lower bounds of the aggregate.
- Hard read and hard write medians use 3 GiB per run; the K170 shape runs were taken during a gate and count pass or fail only.
- The device figures come from `/proc/diskstats` of the device holding `/tmp/efs-p1-work` and include any other user of that device (none seen at phase boundaries). Write amplification includes the build's layout, journal and metadata and was not split.
- `make test` and the sanitizer lanes were not run (no product code changed); `ior_scaling.py selftest` and `py_compile` ran on node9900 under Python 3.9.25.
- Which processes were checked: at each phase boundary every process on the host whose command line matches `efsd|efs-fuse|/bin/ior|make_test_summary|sanitizer_check|qualify.py|tsan|asan`, except those under the run's own work directory and the orcd-mini client mount; other kinds of load (an editor, a compile) are not detected, only the load average at the start is recorded.

## 9. Addendum: fstor007 controls and K171 reproduction (Nov 25, 15:21 to 17:12 local)

- **Source and build:** devel `6ede10a1e` (not the older `ee69fc295` of sections 3 and 3a; the K171 question is about current code), one gzipped `git archive`, built on fstor007 with `EFS_FUSE_PREFIX=/tmp/efs-p1-fuse make -j16 efsd efs-fuse efs-mgmt EFS_GIT_ID=<commit> EFS_GIT_DESCRIBE=6ede10a1e-p1`; `efsd --version`: `6ede10a1e-p1 (branch devel, ...)`. Harness: `scripts/evidence/ior/ior_scaling.py` of that commit, with `--set-env EFS_PUT_TICKET_DBG=1 --set-env EFS_OPID_TRACE=1` for the K171 runs. Host quiet at the start (load 1.0 to 3.0; the coordinator kept other sessions off). Raw results: `~/efs-artifacts/p1-ior-20261124/fstor007-6ede10a1e/` (top-level `SHA256SUMS`, 1446 lines).
- **Reproduce:** `bash scripts/evidence/ior/disk_ceiling.sh /tmp/efs-p1-fio 2g` (create the directory first); TCP cell: `ior_scaling.py run ... --np 16 --mounts 4 --easy-b 2g --hard-s 4000 --members 3 --runs 1`; K171: the same with `--members 6 --runs 1` once per call (a failed run keeps its stores, which fills the work directory and makes `efsd` refuse the 200 GiB quota; delete the work tree between calls), `--rdma-dev mlx5_0` for RDMA.
- **F5 controls.** fio on fstor007 (16 jobs, 2 GiB each): buffered write 2 MiB 225 MiB/s, `O_DIRECT` write 2 MiB 290 MiB/s, buffered 47008 bytes 389 MiB/s, `O_DIRECT` read 2 MiB 7319 MiB/s. TCP, 3 members, one valid run: easy write 100, easy read 3767, hard write 39, hard read 244 MiB/s. **Conclusion:** RDMA's low write numbers in section 3a are the host's disk (the device wrote 269 to 293 MB/s against a 236 to 305 MB/s ceiling); RDMA is not shown slower than TCP on the same host. Read figures (RDMA 3.4 to 3.8 GiB/s, TCP 3.8) are below the 7.3 GiB/s read ceiling and not explained.
- **K171 reproduction, hard write failing shape (6 members, 4 mounts x 4 tasks, trace on, 13 attempts):**

| transport | attempts | valid | K171 close failure (hard write) | easy-write failure (EAGAIN or partial write) |
|---|---|---|---|---|
| RDMA | 7 | 3 | 1 (first attempt, mount 3) | 3 |
| TCP | 6 | 3 | 0 | 3 |

  The close failure did **not** recur in 12 further attempts (hard write completed in 6 of 6 valid runs, 33 to 39 MiB/s), so K171 reproduced once in 7 RDMA attempts on current code and 0 of 6 on TCP: the transport is not shown to matter, and the rate is low. In the one trace of it (`k171-rdma-first/k171-rdma-n6-r1`, mount 3, failed 20:35:38.673 UTC): every `put-ticket admit batch` logged `rc=0` and no nonzero rc exists in the mount log, so the ledger and the stream slot are **not** the BUSY source; flushes were slow (`fsync-split flush_ms=11647`, then 9345) and the 8 s held-unit flush deadline (`write.c:2858`, `total_ms=8039`) expired while the fragment PUTs of one inode were waiting for acks: at the deadline the client logged six `put ino=... rc=-13` lines (`write.c:4453`) and five `put_fragments ... degraded acknowledgement ... why=budget` lines (`write.c:4083`), then `dcache-flush-fail`, `report-sync-fail`, `flush-meta` and EIO at close. The members logged no refusal. So: slow fragment acks on a slow disk run past an 8 s budget and the deadline turns them into BUSY. Whether the data of the failed close was lost was **not** checked: the harness stops the cluster after a failed phase and no readback was made.
- **New finding F6 (easy write EAGAIN, open):** in 6 of 13 trace-on attempts on 6ede10a1e (a rate of the traced build only, see section 10; RDMA 3 of 7, TCP 3 of 6; an earlier version of this line said 6 of 12 and left out the first RDMA attempt, whose easy write passed) the easy write failed with ior `write() failed Resource temporarily unavailable` (4 of 6) or `partial write()` (2 of 6) at 4 tasks per mount; client log `write-admission-fail entry=write_buf stage=buffer ... rc=-11` with `now_ms` already past `deadline_ms` by 349 ms to 2.5 s, and no `write-pressure-exhausted` line. The 11 attempts of section 3a (older code `ee69fc295`, no trace) had no such failure. **Not separated:** code (`6ede10a1e` against `ee69fc295`) from the two trace switches from the slow disk (flushes of 8 to 18 s); the controls of section 10 ran on Nov 26. (An earlier version said the trace writes much more log: it does not, see section 10.) EAGAIN reaching the application is an application-visible failure for K153's pressure wait; this page does not assign it.
- **Not done on Nov 25** (the first and third were done on Nov 26, section 10)**:** trace-off controls on `6ede10a1e`; any run on node9900 with the current code; a readback after a failed close; `dmesg` before and after (not read).

## 10. Addendum: K172 controls on fstor007 (Nov 26, 06:23 to 09:50 host time, EST)

**Purpose:** separate the K172 candidates (code, trace switches, slow disk) and look for K171 again. Same host, disk, harness and failing shape as section 9: 6 loopback members, 16 tasks over 4 mounts, easy 2 GiB per task in 2 MiB transfers, hard 4000 segments of 47008 bytes, quota 200 GiB, RDMA on `mlx5_0`, buffered I/O, 1800 s phase deadline, one harness call per attempt, `--readback`.

**Result:** with both trace switches off, 0 failures in 12 attempts; with `EFS_PUT_TICKET_DBG=1 EFS_OPID_TRACE=1` on the same day, same binaries, 5 failures in 6 attempts.

| arm | build | attempts | valid | hard-write `close()` failed (K171 shape) | easy-write EAGAIN or partial write (K172 shape) | easy-write EIO | attempts that reached the hard-write close |
|---|---|---|---|---|---|---|---|
| trace off | `6ede10a1e` | 6 | 6 | 0 | 0 | 0 | 6 |
| trace off | `ee69fc295` | 6 | 6 | 0 | 0 | 0 | 6 |
| trace on | `6ede10a1e` | 6 | 1 | 2 | 2 | 1 | 3 |

**How to read the rates:** "6 of 13" (section 9) and "5 of 6" (here) are failure rates of the build **running with both trace switches on**. Without them, 12 of 12 attempts passed the same day (6 on `6ede10a1e`, 6 on `ee69fc295`). The two arms ran in sequence, not alternated. This page does not name the trace as the cause.

- **Trace off** (06:23:21 to 08:02:54, builds alternating): in all 12, no ior warning, no `write-admission-fail`, no `put quota backpressure`, no refused stop, no leftover client. Medians are not computed; ranges over the 12: easy write 88.5 to 105.0, easy read 3349 to 3771, hard write 28.8 to 35.5, hard read 200 to 273 MiB/s.
- **Slow disk was present in every attempt:** the longest `fsync-split flush_ms` of an attempt was 11.8 to 15.6 s with trace off and 8.7 to 17.7 s with trace on. Slow flushes of this size did not by themselves produce a failure here.
- **Trace on** (09:06:17 to 09:49:41), per attempt:

| attempt | outcome | client log evidence (failing mount) | readback through a fresh mount (content not compared) |
|---|---|---|---|
| a1 | easy write, `write()` EIO and partial writes | mount 3, 14:11:39.490 UTC: the report RPC (type 67) was cut at the write's deadline after 1084 ms; `same-identity lookup for 8000 ms`, then `queries=0 ... ms=0 -> EIO, outcome unknown after the bound`; `write-admission-fail ... stage=buffer ... rc=-5`; later `dcache-flush-fail stage=put-window rc=-13` | 3 of 16 files short (smallest 1749024768 of 2147483648 bytes) |
| a2 | hard write, `close()` failed | mount 3: `report-sync-fail stage=held-unit-flush total_ms=8022 flush_ms=8017 rc=-13` | 4 of 4 files at full size (752128000 bytes) and readable |
| a3 | easy write, EAGAIN and partial writes | mount 0: `write-admission-fail stage=buffer rc=-11`, 7.2 s past the deadline | 4 of 16 files short (smallest 404750336) |
| a4 | valid | none | not applicable |
| a5 | easy write, partial writes (ior retried and exited 0; the harness counts the warnings) | mount 2: `write-admission-fail stage=buffer rc=-11`, first one 2.1 s past the deadline | 16 of 16 files at full size and readable |
| a6 | hard write, `close()` failed | mount 1: `report-sync-fail stage=held-unit-flush total_ms=8024 flush_ms=7882 rc=-13` | 4 of 4 files at full size and readable |

  Short files in a1 and a3 do not show lost data: ior was aborted while writing. The readback does not compare content, and the failing clients stayed mounted during it, so they may still have flushed (all clients then unmounted with exit 0). **Whether a failed `close()` loses data is still not determined:** each hard file is one file per mount with the 4 tasks' segments interleaved, so full size shows only that the highest offset was written; a missing middle segment would read back as zeros without an error. The same holds for the full-size easy files of a5. Only a content check settles it.
- **Member refusals** (`put-upload refused ... rc=-13`, BUSY; the line prints only with `EFS_PUT_TICKET_DBG` set, so its absence with trace off shows nothing). Times are UTC, summed over the six members:

| attempt | refusals | first to last | before the first client failure line | first client failure line |
|---|---|---|---|---|
| a1, a2, a4 | 0 | none | none | a1 14:11:39, a2 14:19:57, a4 none |
| a3 | 825 | 14:20:48 to 14:24:58 | 225 | 14:22:24 |
| a5 | 1366 | 14:34:21 to 14:38:59 | 505 | 14:35:58 |
| a6 | 8945 | 14:40:58 to 14:47:04 | all; the last one 80 s before it | 14:48:24 |

  So refusals accompany three of the five failures and not the other two (a1, a2); a K171-shape failure occurred both without them (a2) and 80 s after the last of them (a6). Whether they take part in a failure was not examined. Section 9's statement that the members logged no refusal is about its one traced attempt only.

- **What the switches change:** `EFS_PUT_TICKET_DBG=1` adds log lines: in the client one per put-ticket admit batch and per settle (`put_ticket_owner.c`), and one per refused admission or failed PUT; in the member one per refused upload or status query, orphan delete and rebuild PUT. `EFS_OPID_TRACE=1` adds client lines for directory creation and for unresolved or rejected operation identities. Each use of both switches found by `grep` in `src` guards a log line. Measured: line counts only. Yesterday's three valid RDMA attempts with them on have 34715 to 39488 `put-ticket` lines (11 to 24 percent of all log lines); the three sampled trace-off attempts have none. Total log size is **not** much different: 26 to 30 MB in those trace-off attempts, 15 to 32 MB in yesterday's trace-on ones. **The time cost per operation was not measured**, and whether or how the switches take part in a failure was not examined.
- **Read of the result, with its limit:** on `6ede10a1e`, 0 of 6 trace-off against 5 of 6 trace-on (two-sided Fisher p = 0.015). The arms ran as consecutive blocks, not alternated, so a change of the host between 08:03 and 09:06 is not excluded by design. K172 (`write()` EAGAIN or short) has so far been seen only with the switches on (11 attempts of section 3a and 12 here without). K171 does **not** need them: its first sighting (section 3a window, `ee69fc295`, Nov 25, 11:12) was without trace. It was more frequent with them in these runs: 2 of the 3 trace-on attempts that reached the hard-write close failed there today and 1 of the 7 in section 9, against 0 of 12 trace-off today (older trace-off runs of section 3a had the one sighting). Zero in 12 trace-off attempts is a rate observation, not an absence. The code difference between the two builds did not show with trace off; `ee69fc295` was not run with trace on.
- **EIO in a1** is a third outcome that section 9 does not list. It is reported as the log shows it; no cause or K row is assigned here.
- **Readback exercise before the timed runs** (`--quota 1G`, 4 tasks, a deliberate full store): `write()` returned EAGAIN or a short count, not ENOSPC (client log `put quota backpressure ... retaining object and ACKs within existing retry budget`, then `write-admission-fail ... rc=-11`; at unmount `stop-refused: unresolved writes`, `cause=unmount-enospc`), and a lazily detached client stayed in teardown after its members stopped until ended with SIGTERM. The timed attempts logged no quota backpressure.
- **Builds:** `6ede10a1e` is section 9's build (`efsd` `ca902fdeccc4fdee...`, `efs-fuse` `0683e5a5f5747db0...`). `ee69fc295` (`ee69fc295a43488db1cd5a9c9caaf99b9116e632`): a tree made from the `6ede10a1e` archive plus a patch, 1078 files matching the commit's blobs and none extra, built with `EFS_FUSE_PREFIX=<libfuse prefix> make -j16 efsd efs-fuse efs-mgmt EFS_GIT_ID=<commit> EFS_GIT_DESCRIBE=ee69fc295-p1` (`efsd` `6c06895b1ab7356621bb9cb4ab233ec9b4df77730527c0b1a8163d587a2249ef`, `efs-fuse` `c93c8398c4a40ae3458da712ca121f889607d7d62dd5355e68fe8b2676ad121d`). Harness: commit `f307c7218` (`ior_scaling.py` sha256 `6f0f9fa859a74596bece6a8a7ac0987567ebadbdb19cd1e397fd1da087cfd6df`); wrapper of `a9b986963` for the trace-off arm and of `fc54c8748` for the trace-on arm.
- **Reproduce** (ior 4.0.0, MPICH `mpiexec`, `~/bin/edelete`; `TREE_NEW`, `TREE_OLD` are built trees; each attempt takes 5 to 9 minutes; the wrapper deletes a failed attempt's work tree and ends its leftover clients):

```sh
IOR=<ior> MPIEXEC=<mpiexec> sh scripts/evidence/ior/k172_controls.sh <out> <work> 6 mlx5_0 devel=TREE_NEW old=TREE_OLD
EXTRA='--set-env EFS_PUT_TICKET_DBG=1 --set-env EFS_OPID_TRACE=1' IOR=<ior> MPIEXEC=<mpiexec> \
  sh scripts/evidence/ior/k172_controls.sh <out-trace> <work> 6 mlx5_0 devel-trace=TREE_NEW
```

- **Raw results:** fstor007 `~/efs-artifacts/p1-ior-20261124/fstor007-k172-20261126/` (`ctl/`, `ctlt/`, the run scripts, patches, build log, `readback-exercise/`; `SHA256SUMS`, 538 lines, sha256 `27143bad1f2601620405d2d34b2d63e31d769fe5b61d4a3d5ad652639869a681`). Host trees `/tmp/efs-p1-*` were removed at 14:52 UTC.
- **Not done:** node9900 controls (host in use by another session) and the read-only check of a loopback RDMA start on node9900; a content check of any readback; trace-on attempts on `ee69fc295`; alternated trace-off and trace-on attempts; the effect of each switch alone; `dmesg` (not read).
