# L1 · One mount as writers increase

**One mount leveled off by 24 writers at about 1,840 creates/s with one leader, compared with J2’s 1,120 at 12 writers with separate leaders.**

| Writers | Creates/s on devel | Creates/s in J2 (I2 for 48) | Median create on devel, ms | 99th percentile on devel, ms |
| --- | --- | --- | --- | --- |
| 1 | 155.35 | 160.32 | 6.526 | 8.257 |
| 8 | 924.15 | 897.80 | 8.199 | 15.584 |
| 12 | 1,296.86 | 1,120.87 | 8.641 | 17.600 |
| 16 | 1,568.61 | 1,105.38 | 9.174 | 21.498 |
| 24 | 1,831.30 | 1,108.80 | 11.586 | 27.576 |
| 48 (I2) | 1,847.62 | 1,114.36 | 21.702 | 76.831 |

Throughput rose 21.0% from 12 to 16 writers and another 16.7% from 16 to 24. Doubling from 24 to 48 added just 0.89%, while the 99th percentile rose from 27.576 to 76.831 ms. The tested points locate the plateau by 24 writers. They cannot establish its exact onset between samples.

J2 had already leveled off by 12 writers near 1,120 creates/s. The devel rate at 24 was 65.2% higher than in J2. Leader placement also changed. J2 and I2 had separate leaders, so this difference cannot be assigned to the metadata engine alone. [L3](l3-leaders.md) compares leadership arrangements within devel.

Tracker samples showed E0 shared cluster holds on both hosts. They establish co-tenancy, without measuring anyone else's load. Groups 0 and 2 were led by members 1 and 1 at both boundaries of every L1 cell. No other L workload ran alongside this series. [J2](../astra-next-20261230j/j2-one-mount.md) and [I2](../astra-next-20261230i/i2-create-limit.md) were separate runs on v1.0.3-alpha, also with E0 holds. The earlier 48-writer result came from I2. I checked each reference rate against the original 10,000 timing triples.

## Method and commands

EFS `devel` at `7a1711b8fcea05ed47955c56dbe278e2334f2167`. Three private members on fcstor012, private efs-fuse mounts on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One store per member, 16 GiB quota per member. Each case ran once with the new binaries built from this tree. One plain mount stayed up for these six cells, without a tracer or helper. The private cluster used fresh stores. Each writer had a fresh directory and the writers divided 10,000 file numbers round-robin. A barrier released the threads together. Each `openat(O_CREAT | O_EXCL | O_WRONLY)` created an empty file and was immediately followed by `close`.

Elapsed time spans the earliest open through the last close on the fstor007 monotonic clock. Each latency spans open through close for one file. I averaged the middle two samples for the median and used rank 9,900 for the 99th percentile. These figures include the writer's system calls. [L2](l2-one-create.md) separates the mount's CREATE and RELEASE callbacks on the same cluster after this plain mount detached.

These are the original driver commands on the Mac. The saved scripts for each run in [paths.md](paths.md) give the literal stage and launch commands and inline code. The run paths are single-use. Reproduction requires free ports, fresh names and tracker holds.

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the
python3 -Bu nextl/series.py single >nextl/single.log 2>&1
```

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextl
python3 -B compare.py
python3 -B report1.py --publish
```
