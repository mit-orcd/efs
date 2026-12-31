# I2 · Create rate by mount and writer count

**At four mounts the rate rose from 1,306 to 2,077 creates/s at 12 and 24 total writers, reached about 3,000 at 48 and stayed near that rate through 192. With 48 writers, one mount was 62.9% slower than four mounts with 12 each.**

| Mounts | Writers per mount | Writers in all | Creates/s in sum | Median create, ms | 99th percentile, ms | Run |
| --- | --- | --- | --- | --- | --- | --- |
| 4 | 3 | 12 | 1,305.72 | 8.902 | 15.068 | I2 |
| 4 | 6 | 24 | 2,077.33 | 10.729 | 24.562 | I2 |
| 4 | 24 | 96 | 2,992.17 | 26.859 | 92.596 | I2 |
| 4 | 48 | 192 | 2,914.06 | 51.986 | 218.488 | I2 |
| 1 | 48 | 48 | 1,114.36 | 34.669 | 139.969 | I2 |
| 4 | 12 | 48 | 3,007.53 | 14.631 | 35.092 | H2 |
| 8 | 12 | 96 | 3,071.52 | 28.830 | 71.236 | H2 |

The final two rows are [H2 A](../astra-next-20261230h/h2-member-limit.md). I used the retained per-create records for their percentiles. Both hosts were shared. The tracker listed the E0 shared cluster on fcstor012 and fstor007 throughout the sampled intervals. I3 stopped before I2 started. The H2 A runs overlapped H4's background split and finished before the release hold noted in H2.

Distributing the same 48 writers across four mounts gave 2.70 times the rate. Once four mounts reached the plateau, doubling the mounts at 12 writers per mount added only 2.13%. This supports both a per-mount limit and another limit shared by the mounts. These observations alone cannot separate member work from other shared resources. At four mounts, going from 24 to 48 writers per mount increased the 99th percentile from 92.596 to 218.488 ms.

## Group 0 leader, ranked by voluntary switches

| Mounts × writers per mount | Thread name | Threads at end | Voluntary switches | Voluntary per create | Nonvoluntary switches |
| --- | --- | --- | --- | --- | --- |
| 4 × 3 | efsd | 103 | 3,159,555 | 78.9889 | 54,878 |
| 4 × 3 | efs-packer | 1 | 858 | 0.0215 | 15 |
| 4 × 3 | efsd-query | 9 | 317 | 0.0079 | 0 |
| 4 × 3 | Ranks 4 and 5 | NOTRUN¹ | NOTRUN¹ | NOTRUN¹ | NOTRUN¹ |
| 4 × 6 | efsd | 158 | 2,636,305 | 65.9076 | 57,776 |
| 4 × 6 | efsd-query | 9 | 997 | 0.0249 | 1,215 |
| 4 × 6 | efs-packer | 1 | 795 | 0.0199 | 10 |
| 4 × 6 | Ranks 4 and 5 | NOTRUN¹ | NOTRUN¹ | NOTRUN¹ | NOTRUN¹ |
| 4 × 24 | efsd | 326 | 2,413,197 | 60.3299 | 63,763 |
| 4 × 24 | efs-packer | 1 | 306 | 0.0076 | 5 |
| 4 × 24 | efsd-query | 9 | 138 | 0.0034 | 1 |
| 4 × 24 | Ranks 4 and 5 | NOTRUN¹ | NOTRUN¹ | NOTRUN¹ | NOTRUN¹ |
| 4 × 48 | efsd | 326 | 2,423,163 | 60.5791 | 67,262 |
| 4 × 48 | efs-packer | 1 | 304 | 0.0076 | 0 |
| 4 × 48 | efsd-query | 9 | 145 | 0.0036 | 2 |
| 4 × 48 | Ranks 4 and 5 | NOTRUN¹ | NOTRUN¹ | NOTRUN¹ | NOTRUN¹ |
| 1 × 48 | efsd | 107 | 816,442 | 81.6442 | 13,540 |
| 1 × 48 | efs-packer | 1 | 186 | 0.0186 | 5 |
| 1 × 48 | efsd-query | 9 | 93 | 0.0093 | 1 |
| 1 × 48 | Ranks 4 and 5 | NOTRUN¹ | NOTRUN¹ | NOTRUN¹ | NOTRUN¹ |

¹ **NOTRUN** for fourth and fifth names in every cell. Exactly three distinct kernel names appeared. The label `efsd` groups many threads, so its count does not identify the function that made them wait.

| Mounts × writers per mount | Threads before | Threads after | New at end | Gone from start |
| --- | --- | --- | --- | --- |
| 4 × 3 | 51 | 113 | 62 | 0 |
| 4 × 6 | 70 | 168 | 98 | 0 |
| 4 × 24 | 84 | 336 | 252 | 0 |
| 4 × 48 | 84 | 336 | 252 | 0 |
| 1 × 48 | 81 | 117 | 36 | 0 |

I matched TIDs and kernel start ticks to avoid counting a reused ID as the same thread. The tables give the change in each name's summed counters from before to after, including the counts of new threads from zero. No starting thread vanished or changed name and no listed task disappeared during either read. A thread that lived entirely between the two snapshots would be invisible. Both differences, endpoint sums and the contributions from matching and new threads are in `nexti/i2-switches.csv`.

## Method and commands

EFS `v1.0.3-alpha` at `cb0b11071875293ca12c922ddaca019176bfc16a`. Three private members on fcstor012, private efs-fuse mounts on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One store per member, 16 GiB quota per member. Each case ran once with the verified binaries retained from F through H. Ports 24290–24292. One fresh cluster, five untraced runs in the requested order, fresh mounts per cell, one fresh directory per writer and 10,000 empty exclusive creates per mount. I released the writers together after the first member readings. The throughput denominator is first open start to last close return across all mounts. Each duration spans `openat(O_CREAT|O_EXCL)` through the immediate `close`, as in H2. I pooled calls from all mounts for each cell. The 99th percentile is the nearest rank, and the median averages the central pair. The CSV also retains open-only percentiles.

Member 1 (PID 4152195) led group 0, and member 3 led group 2 at all ten endpoints. The supervisor read `efs-mgmt raft-status` on all three members around each cell and verified the leader before reading its `/proc/PID/task/TID/status` and start ticks. I kept all 30 raw Raft readings, ten full task snapshots, extracts and writer records. No tracer or profiling helper was loaded.

These are the original driver commands on the Mac. The four saved scripts per run in [paths.md](paths.md) give the literal stage and launch commands and inline code. The run paths are single-use. Reproduction requires free ports, fresh names and tracker holds.

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the
python3 -Bu nexti/series.py writers >nexti/writers.log 2>&1
```

The following shows one of the ten endpoint collections on fcstor012 and the helper build on fstor007. The exact order and supervisor code appear in [paths.md](paths.md).

```sh
for port in 24290 24291 24292; do "$HOME/orcd/scratch/efs/astra-f-build-fcstor012-20261229f/efs-mgmt" raft-status "10.1.223.66:$port"; done
gcc -O2 -std=gnu11 -pthread writers.c -o writers
```

The Mac reduction used `python3 -B nexti/rate.py` and `python3 -B nexti/report2.py`.
