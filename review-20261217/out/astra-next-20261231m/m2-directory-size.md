# M2 · Directory size

**From 1,000 to 1,000,000 names, create rate fell 45.7% and unlink rate fell 80.9%. The million-name listing took 1.784 s.**

| Names in the directory | Create/s | Stat/s | Unlink/s | Full listing, s | Names listed per s | Fill time to this size, s |
| --- | --- | --- | --- | --- | --- | --- |
| 1,000 | 158.48 | 41,818.60 | 627.57 | 0.003756 | 266,211.69 | 6.96 |
| 10,000 | 160.56 | 39,552.70 | 627.17 | 0.019947 | 501,333.87 | 65.43 |
| 100,000 | 92.09 | 33,700.24 | 185.25 | 0.296417 | 337,362.03 | 784.79 |
| 1,000,000 | 86.08 | 30,499.07 | 120.14 | 1.783777 | 560,608.18 | 10,905.64 |

First fill — Tracker samples showed E0 shared cluster holds on both hosts. They identify shared use without measuring the other workloads. Continuation — Tracker samples showed Astra consolidation 1.0.5 through 1.0.19, E0 shared cluster on fcstor012 and E0 shared cluster on fstor007. They identify shared use without measuring the other workloads. The directory returned to its target size before each listing. Fill time is cumulative active fill time, excluding all probes, leadership checks and management commands.

| Names | Store bytes, member 1 | Member 2 | Member 3 | Bytes per name per member |
| --- | --- | --- | --- | --- |
| 1,000 | 0 | 0 | 0 | 0.0000 |
| 10,000 | 0 | 0 | 0 | 0.0000 |
| 100,000 | 0 | 0 | 0 | 0.0000 |
| 1,000,000 | 0 | 0 | 0 | 0.0000 |

All three reported byte counts and bytes per name stayed at zero. A factor is undefined for zero divided by zero. This counter cannot give the disk space consumed by directory metadata.

## Changes from 1,000 to 1,000,000 names

- Create rate fell by 45.7% (0.543×).
- Random stat rate fell by 27.1% (0.729×).
- Unlink rate fell by 80.9% (0.191×).
- Full listing time rose by 47,386.2% (474.862×).
- Names listed per second rose by 110.6% (2.106×).
- Cumulative fill time rose by 156,509.4% (1,566.094×).

The step times were 6.96, 58.47, 719.36, 10,120.84 seconds for the successive additions of 1,000, 9,000, 90,000 and 900,000 names. Create and unlink rates held near their initial levels at 10,000 names and were substantially lower at 100,000. Listing speed varied across the four sizes. There was one observation at each size, so the measurements do not separate directory size from elapsed time or changes in shared load.

## Method and commands

EFS `devel` at `7a1711b8fcea05ed47955c56dbe278e2334f2167`. Three private members on fcstor012, private efs-fuse mounts on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One store per member, 64 GiB quota per member. Each cell ran once with the verified binaries from L. The first fill completed at 1,000 names with member 1 leading both groups at both checks. The Mac analysis recovered all 1,000 timings directly from `fill1000.ops` because a duplicate keyword in the test logger raised an exception after those timings, leadership checks and storage counters had been saved. The NOTRUN line in the first supervisor log refers to the summary that failed to print. The mount detached and all three members stopped normally. After correcting the logger, I restarted the same M2 stores with new tracker holds and continued at the first create probe. No cell ran twice. The first probe therefore had a fresh attachment. On restart, the initial leaders of groups 0 and 2 were members 1 and 2. I moved group 2 once to member 1 and waited for all three views to agree. All three raft-status views agreed on member 1 for both groups before and after all 19 cells.

One plain mount at a time and one directory served all four sizes. Twelve C threads used one shared directory descriptor. Each fill added empty files with exclusive open and immediate close. Before adding the next batch, I created 10,000 additional files, ran 10,000 random stats on the original names and unlinked just the additional names. Stat choices were uniform with replacement using seed 20261231 plus the target size. The random indices were generated before timing. Each listing used opendir, readdir to end and closedir, excluded dot entries and checked the exact count. Times span the first start through the last return on CLOCK_MONOTONIC. The listing is a single traversal.

I read `efs-mgmt status` immediately after each fill. The exact per-member `bytes: used=` line is printed by `src/mgmt/efs_mgmt.c:609` from STATUS. It comes from the member usage counter in `src/server/handler.c:1234`, which counts data and segment bytes (`src/server/store.c:3487` and `src/server/segment_store.c:412`). Empty files add no payload. The last column divides mean reported member bytes by the target name count. No store directory was walked.

These are the original driver commands on the Mac. The saved scripts for each run in [paths.md](paths.md) give the literal stage and launch commands and inline code. The run paths are single-use. Reproduction requires free ports, fresh names and tracker holds.

```sh
cd "/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextm"
python3 -Bu run.py m2 >m2.log 2>&1
python3 -Bu run.py m2b >m2b.log 2>&1
```

```sh
python3 -B report2.py --publish
```
