# ior scaling baseline: 3, 6 and 9 members on one host, TCP (Task P1, H6)

**Verdict (D48 acceptance T4, TCP on node9900, one host): FAIL on all four categories under D48's rule; RDMA NOTRUN.** With four mounts and 16 ior tasks, the median rises with the member count only for easy write (538, 710, 861 MiB/s), and not by more than the run-to-run spread; easy read (about 9 GiB/s), hard write and hard read are flat. The answer to the saturation question is in [section 4](#4-is-the-cluster-the-limit-on-one-host): on one host, with one mount, the **client** is the limit; with four mounts the **cluster is not saturated** in hard write, hard read or easy read, and **one disk is** the limit for easy write by 9 members. So "more members" cannot show more throughput on this shape, and the page names the shape that could ([section 6](#6-what-d48-needs)).

- **Purpose and gate:** build the ior scaling harness (H6 of the [Stage 2 run map](stage2-run-map-20261122.md), D48 [acceptance T4](../decisions.md#d48--alpha-10-cluster-sizes-3-6-and-9-ior-throughput-must-rise-with-the-member-count-user-nov-10)) and take a first baseline.
- **Tested source:** devel `5307d5d24` merged into branch `claude/p1-ior-scaling-b4adec` (merge `ee69fc295`); only scripts under `scripts/evidence/ior/` differ from devel, so the binaries are devel's. Built on node9900 from one gzipped `git archive` of `ee69fc295`: `make -j16 efsd efs-fuse efs-mgmt EFS_GIT_ID=ee69fc295a43488db1cd5a9c9caaf99b9116e632 EFS_GIT_DESCRIBE=ee69fc295-p1 EFS_GIT_BRANCH=p1-ior` with `EFS_FUSE_PREFIX=/data1/efs/deps/libfuse` (read only). `efsd --version`: `ee69fc295-p1 (branch p1-ior, built 2026-11-25T01:02:57Z on node9900)`. Production build, not the fault build.
- **Raw results (outside Git):** `~/efs-artifacts/p1-ior-20261124/` on node9900 (shared home), 19 MB, `SHA256SUMS` (407 files; ). Holds `base/` (the baseline), `ctl2/`, `ctl3/`, `ctl4/` (controls), `disk_ceiling.out`, the `*.load` files and the harness as run.

## 1. Environment and tools

- node9900: 192 CPUs, 376 GiB RAM, RHEL 9, Python 3.9.25, gcc 11.5.0, `/tmp` on `/dev/md0` (1.8 TB, one md device). Members, stores and mounts all under `/tmp/efs-p1-work` on that device; transport TCP (`EFS_TRANSPORT=tcp`), buffered I/O (ior POSIX, no `-B`), `--quota 200G` per member, `--discovery-port 0`, build-default packing and 2+1 layout (not set by the harness).
- ior 4.0.0, built as the user under `$HOME/efs-tools/ior-4.0.0/` with MPICH 4.1.1 from `~/anaconda3` (`MPICH_CC=gcc`, gcc 11.5.0): recipe `scripts/evidence/ior/build_ior.sh`. Tarball `ior-4.0.0.tar.gz` from `https://github.com/hpc/ior/releases/download/4.0.0/ior-4.0.0.tar.gz`, 363141 bytes (the size the release API states), **sha256 `510b7d4ad0f287375848121aa5a1f9842db077c1d81ad0dde738e96255298158`**. The release publishes no checksum, so the size match and this recorded hash are the whole check (the coordinator accepted that). Installed `ior` sha256 `4c2a1196bef41eb97768ca37f409319cc691939c4fd6a2ca637ecbaa1eae2470`, for comparing a rebuild.
- Harness: `scripts/evidence/ior/ior_scaling.py` (`run`, `summarize`, `selftest`), ceiling script `scripts/evidence/ior/disk_ceiling.sh`, README `scripts/evidence/ior/README.md`.

## 2. Workload (identical for 3, 6 and 9 members)

Per run: fresh stores, N members on `127.0.0.1:18900..` (seed listens, the others `--join`; ready when every member answers `efs-mgmt raft-getattr`), **four mounts** via `scripts/client.sh`, four ior jobs (one per mount, 4 tasks each, 16 tasks in all, run concurrently, the throughputs add), phases in this order, **remount before each read phase** (client caches), unmount, stop. No sleeps; the 1 s sampler tick is a measurement interval.

| category | ior options (per job, 4 tasks) | per run |
|---|---|---|
| easy write / read | `-a POSIX -F -e -C -i 1 -t 2m -b 512m -w -k` / `-r -k` (file per process, 2 MiB sequential, IO500 ior-easy shape; `-C` reads another task's file) | 8 GiB |
| hard write / read | `-a POSIX -e -C -i 1 -t 47008 -b 47008 -s 4000 -w -k` / `-r -k` (shared file per mount, 47008-byte interleaved transfers, IO500 ior-hard shape) | 3 GiB (4 shared files) |

**Load rule until K170 is fixed:** at most 8 tasks per mount (this baseline uses 4); a mount offered 16 easy-write tasks fails with ENOMEM (F1, K170). Why four mounts: see section 4, one mount is the limit. Why 16 tasks of 512 MiB and 4000 segments: the single-mount client fails above 8 tasks, and these sizes make a run take under two minutes so that three runs per size fit one quiet window. The IO500 stonewalling (`-D`) and `-O` verify options are not used.

Command (per size set, in `screen`, `SCREENDIR=$HOME/.screen`):

```bash
python3 scripts/evidence/ior/ior_scaling.py run --tree TREE --ior $HOME/efs-tools/ior-4.0.0/bin/ior \
  --mpiexec $HOME/anaconda3/bin/mpiexec --work /tmp/efs-p1-work --out OUT --tag tcp --members 3,6,9 \
  --runs 3 --np 16 --mounts 4 --easy-b 512m --hard-s 4000
python3 scripts/evidence/ior/ior_scaling.py summarize --out OUT
```

Prerequisites: a production build in `TREE` (above), ior as in section 1, an idle host (check `uptime` and `pgrep -u $USER -af 'make_test_summary|sanitizer_check|qualify.py'`; the harness records both with every run), not 22:00 to 00:00. Cleanup: the harness stops members and mounts and deletes its work tree; delete `TREE` and the run directory with `~/bin/edelete --force --delete`. Runs interleave the sizes within each repeat (3, 6, 9, then again) so a slow period hits every size.

## 3. Baseline (TCP, node9900, 20:51 to 21:01 local, Nov 24)

Nine runs, no ior or member failure, `errors=[]` in all `result.json`. Load average at the start of a run was 2.0 to 17.5, **all of it from the previous run of this harness** (no other user's gate, `other_gate_procs` empty in all nine; the only other efs process seen was the long-lived `efs-fuse` of the orcd-mini mount, whose activity was not measured). Median MiB/s, with min..max, n=3 runs each:

| category | 3 members | 6 members | 9 members | D48 rule (median higher at each step by more than the spread) |
|---|---|---|---|---|
| easy write | 538 (485..583) | 710 (623..813) | 861 (688..868) | **does not rise**: steps +172 and +151, spreads 98, 190, 180 |
| easy read | 8986 (7891..9114) | 9149 (9045..9161) | 9079 (8968..9092) | **does not rise**: flat |
| hard write | 172 (154..183) | 162 (146..165) | 174 (169..187) | **does not rise**: flat, within spread |
| hard read | 349 (335..358) | 340 (322..343) | 346 (324..431) | **does not rise**: flat |

Spread is max minus min of the three runs; a step counts only when it exceeds the larger spread of its two cells. Easy write is rising in the medians (+32 %, then +21 %) but the runs overlap; three runs are too few to call a rise this noisy, and this is not tuned to make it rise.

Mean cores busy (of 192) and disk traffic of the host while each phase ran (three-run means; `efsd` is the sum over all members, `fuse` the four efs-fuse clients; the efs-fuse figure of the read phases is unreliable, see limits):

| members | phase | host cores | efsd | efs-fuse | ior | disk write MB/s | disk read MB/s |
|---|---|---|---|---|---|---|---|
| 3 | easy write | 14.8 | 8.7 | 1.4 | 1.2 | 1222 | 0 |
| 6 | easy write | 18.5 | 10.4 | 2.9 | 0.7 | 1501 | 0 |
| 9 | easy write | 18.6 | 10.3 | 3.4 | 1.0 | 1556 | 0 |
| 3 / 6 / 9 | easy read | 27.4 / 17.4 / 22.8 | 11.1 / 6.6 / 9.2 | n/r | 0.0 | 1 to 2 | 5242 / 3042 / 4348 |
| 3 / 6 / 9 | hard write | 13.7 / 15.1 / 14.5 | 6.5 / 7.3 / 7.2 | 2.2 / 2.3 / 2.3 | 1.9 / 1.5 / 1.6 | 715 / 659 / 749 | 504 / 585 / 469 |
| 3 / 6 / 9 | hard read | 12.0 / 12.2 / 11.4 | 4.6 / 5.0 / 4.6 | 3.9 / 3.7 / 3.6 | 0.1 / 0.2 / 0.1 | 2 to 4 | 2242 / 2111 / 2076 |

Memory in use stayed 20 to 21 GiB of 376.

## 4. Is the cluster the limit on one host?

Single runs per cell (indicative, not medians), 3 members unless stated, all on node9900 on the same build; `ctl2/ctl3/ctl4` in the artifacts. MiB/s:

| load | easy write | easy read | hard write | hard read |
|---|---|---|---|---|
| 1 mount, 4 tasks | 496 | 4848 | 76 | 93 |
| 1 mount, 8 tasks | 509 | 5747 | 36 | 110 |
| 1 mount, 12 tasks | invalid ior options (`-b 683m` is not a multiple of `-t 2m`; ior refused, not a result) | n/a | 34 | 133 |
| 1 mount, 16 tasks | **ENOMEM** | n/a | 56 | 184 |
| 1 mount, 8 tasks, 6 / 9 members | 622 / 608 | 5704 / 5847 | 44 / 35 | 110 / 106 |
| 2 mounts, 8 tasks, 3 / 9 members | 541 / 827 | 7272 / 7228 | 119 / 111 | 184 / 183 |
| 4 mounts, 8 tasks, 3 / 9 members | 534 / 703 | 8245 / 7985 | 228 / 207 | 1393 / 1305 |

Disk ceiling of the backing directory (fio, 16 jobs, 2 GiB each, `scripts/evidence/ior/disk_ceiling.sh`, `disk_ceiling.out`): **1986 MiB/s buffered and 1587 MiB/s O_DIRECT at 2 MiB; 1793 MiB/s buffered at 47008 bytes**; O_DIRECT at 47008 is not valid (unaligned), no figure.

What the measurements show:

1. **One mount is the limit, and it breaks.** With one mount, 4 and 8 tasks give the same easy write (496, 509 MiB/s) while hard write is 36 to 76 MiB/s and rises 36, 119, 228 with 1, 2, 4 mounts at 3 members. With 16 tasks on one mount `write()` returns ENOMEM in easy write (8 tasks pass; 12 was never run validly, see the table). The efs-fuse log of the failing run says `dcache-pressure live=211025920 reserved=55443456 backing=234881024 limit=402653184 request=5242880 ... failed=body` (limit 384 MiB). `dcache-pressure` lines also appear in runs that pass (hard write, 1415 lines at 12 tasks): they are the normal wait path; only the easy write at 16 tasks ends in ENOMEM. Details of the ENOMEM in section 5. So with one client mount, the client, not the member count, decides throughput; the 16-task first attempt of this task failed at easy write for that reason. This is a **finding** (section 5, F1). No limit was raised.
2. **The host is not CPU- or memory-bound.** 12 to 27 of 192 cores busy in every phase of the baseline, 20 GiB of 376 used, efsd 4.6 to 11 cores over all members.
3. **The disk is the limit for easy write on one host, from about 9 members.** Easy write puts 1222, 1501 and 1556 MB/s on the device for 564, 745 and 903 MB/s of user data (write amplification 2.2, 2.0, 1.7), against a fio ceiling of 2083 MB/s (buffered). At 9 members the device is at 75 % of its fio ceiling, so the user-data ceiling is near 1.0 to 1.2 GB/s, which 861 MiB/s is approaching. Six or more members on one `md0` device share the same device, so adding members adds no bandwidth, only more writers of the same bytes.
4. **Hard write, hard read and easy read are not cluster-limited at this client load.** Hard categories are small-operation latency bound: at 4 mounts and 16 tasks no resource is near a limit (efsd 5 to 7 cores, efs-fuse 2 to 4, disk write 700 MB/s of 1800), and the figures move with the number of mounts, not with the member count. Easy read runs at 9 GiB/s, above the disk ceiling: it is served by the host page cache (disk reads 2 to 5 GB/s, 20 GiB of 376 used, the files 8 GiB), so on one host it measures the cache and the client path.
5. **So the load at which the cluster is the limit was found only for easy write at 3 members** (4 mounts: 534 to 540 MiB/s regardless of one, two or four mounts, device at 1.2 of 2.0 GB/s). For the other three categories no load that the one host's clients could generate in this task (up to 4 mounts, 16 tasks) saturates even the 3-member cluster. More mounts (8 or more) were not tried: not run.

## 5. Findings (for K rows)

- **F1: one efs-fuse mount fails an easy write with ENOMEM at 16 concurrent tasks.** Repro: `ior_scaling.py run --members 3 --runs 1 --np 16 --mounts 1 --easy-b 512m --hard-s 4000` on a production build (3 members, TCP, node9900, devel `5307d5d24` code); easy write stops with `write(...) failed Cannot allocate memory` after `partial write(), 1048576 of 2097152 bytes`; it failed in both runs made (`ctl2/np16-n3-r1` and the first attempt); 4 and 8 tasks pass. Hard write and read pass at 16 tasks. The smallest shape (tasks between 8 and 16, 1 MiB transfers) is owed, see the next paragraph. Overlaps the pressure-wait work of Z5/K153 (K153 records "no fail-fast ENOMEM for a request above the budget"); no code was touched.

**What the client log shows about the ENOMEM** (run `ctl2/np16-n3-r1`, from the saved `efs-fuse-mnt.log`, read after the run; no new run): (1) *At once, not at the deadline.* 17 `write-admission-fail entry=write_buf stage=buffer ... size=1048576 rc=-12` lines, the first 0.39 s after the first `dcache-pressure` line, each with `deadline_ms - now_ms` about 29 600 ms: the caller's deadline was unused. The log has **no `write-pressure-exhausted` line** (that is the path that returns EAGAIN at the deadline). By the code, ENOMEM comes from the `admission != EFS_ERR_BUSY` returns of `fuse_write_admit_run` (`src/client/efs_fuse/write.c` lines 68, 93, 117 and 172), i.e. the reserve returned a status that is neither success nor BUSY, so the writer is failed instead of waiting; which of the four lines fired is not in the log. (2) *Data was draining.* While the pressure lines continued (01:09:44 to 01:10:24, 2110 lines) the members' `put` counters rose steadily (member 2: 308 MB at 01:09:48, 716 MB at :53, 1.18 GB at :58, 1.6 GB at 01:10:03, about 80 MB/s per member, about 250 MB/s over three) and stopped only at 3.83 GB per member at 01:10:38 when the run's phases ended. So the members were taking data, the client buffer (211 MB live + 55 MB reserved of 384 MiB) was full of dirty data, and a writer offered more than that should have been slowed (the wait path exists) rather than failed. (3) *Shape runs for K170* (`k170/` in the artifacts, devel code `ee69fc295`, 1 mount, 3 members, TCP, `--mounts 1 --hard-s 500`, one run each, 22:14 and 22:15 local, **while the coordinator's wave 124 gate had just started on the host (load average 7 and 22)**, so only pass or fail counts, not the MiB/s): **16 tasks at 1 MiB transfers (`--easy-t 1m --easy-b 512m`) PASS**: 0 `write-admission-fail` and 0 `write-pressure-exhausted` lines in the client log, easy write 367 MiB/s. **14 tasks at 2 MiB transfers PASS** (0 and 0 lines, 373 MiB/s). 16 tasks at 2 MiB fail (both earlier runs). So the failing shape is between 14 and 16 tasks at 2 MiB, and halving the transfer size at 16 tasks avoids it. The runs for 12, 10 and 9 tasks were not made: I stopped the series (exact pid) when the gate started, and 12 never completed. Owed once, after the gate: 15 tasks at 2 MiB, and 16 tasks at 2 MiB once more on this tree.
- **F2: easy write does not rise by D48's rule on one host** (538, 710, 861 MiB/s, spreads 98 to 190). Saturating resource at 9 members: the single backing device (75 % of the fio ceiling, 1.7 times write amplification); at 3 members: the cluster (device at 59 %). On one `md0` the requirement cannot be met by more members.
- **F3: hard write, hard read and easy read do not rise** (172/162/174, 349/340/346, 8986/9149/9079). At this load nothing is saturated (hard) or the page cache serves it (easy read), so the result says the client load, not the cluster, is the limit. Not a regression and not a correctness failure; it shows the one-host shape cannot test D48 T4 for these three.

## 6. What D48 needs

The rule needs a load at which the 3-member cluster is the limit and members that add real bandwidth. One host gives neither: the members share one device, one memory and one set of CPUs, and one host cannot generate enough client load without the client becoming the limit (F1). The shape that can: **members on one host and the ior clients on the other host over TCP** (node9900 members, fstor007 clients, or the reverse), with enough mounts (8 or more, 4 tasks each) that the clients are not the limit, and, for easy write, **members on separate devices** (several `/tmp` devices or distinct hosts, D48's original shape). Reads need either a data set larger than the page cache or a cache-bypassing read, otherwise they measure memory. RDMA needs fstor007 (`mlx5_0`); the harness accepts `--rdma-dev mlx5_0`.

## 7. Limits and what was not run

- Owed for the ENOMEM row: 15 tasks at 2 MiB and a repeat of 16 tasks at 2 MiB, one run each, after the wave 124 gate has ended on node9900.
- RDMA on fstor007: **NOTRUN** (the coordinator reserved it); ior is installed in the shared home but was not run on fstor007.
- Only one host; no client host separate from the members; 8 or more mounts not tried; no run with members on separate devices.
- Controls in section 4 are one run per cell. The unexplained difference between the 4-mount hard read of the control (1393, 1305 at 8 tasks, 8000 segments) and of the baseline (349, 340 at 16 tasks, 4000 segments) was not investigated.
- efs-fuse CPU in read phases reads 0 in some cells (the sampler finds the client by the mount path in its command line; after a remount the figure is unreliable), so no conclusion rests on it.
- The disk figures come from `/proc/diskstats` of the device holding `/tmp/efs-p1-work` and include any other process using it (none observed); the write amplification includes the 2+1 layout, the journal and metadata and was not split.
- Easy read is served from page cache; the baseline reads files written minutes earlier, with the client remounted but not the host cache.
- The runs took place 20:51 to 21:01, outside the 22:00 to 00:00 compaction window; load average was only my own previous run's.
- `make test` and the sanitizer lanes were not run (no product code changed).
