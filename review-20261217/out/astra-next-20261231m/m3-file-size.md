# M3 · File size

**Files/s stayed nearly level through 64 KiB and fell by about half at 1 MiB, putting the transition between those sizes, with bytes dominant by 16 MiB. Adding fsync increased mean open-to-close time by 2.87 and 4.71 ms at 4 KiB and 1 MiB with one writer, and by 4.54 and 3.26 ms with eight.**

## Write with fsync and read after a fresh attach

| Size | Writers | Write MiB/s | Files/s | Read MiB/s after a fresh attach | SHA-256 equal |
| --- | --- | --- | --- | --- | --- |
| 4 KiB | 1 | 0.24 | 61.56 | 1.06 | Yes · 1,000/1,000 |
| 64 KiB | 1 | 4.00 | 64.05 | 16.85 | Yes · 1,000/1,000 |
| 1 MiB | 1 | 34.93 | 34.93 | 59.79 | Yes · 1,000/1,000 |
| 16 MiB | 1 | 226.46 | 14.15 | 445.95 | Yes · 32/32 |
| 256 MiB | 1 | 431.68 | 1.69 | 794.84 | Yes · 1/1 |
| 4 GiB | 1 | 480.06 | 0.12 | 722.67 | Yes · 1/1 |
| 4 KiB | 8 | 1.09 | 279.15 | 3.68 | Yes · 8,000/8,000 |
| 64 KiB | 8 | 17.50 | 279.99 | 55.96 | Yes · 8,000/8,000 |
| 1 MiB | 8 | 134.14 | 134.14 | 207.37 | Yes · 8,000/8,000 |
| 16 MiB | 8 | 440.23 | 27.51 | 976.53 | Yes · 256/256 |
| 256 MiB | 8 | 500.96 | 1.96 | 2,084.48 | Yes · 8/8 |

Tracker samples showed E0 shared cluster holds on both hosts. They identify shared use without measuring the other workloads. Write and read rates include streaming SHA-256. All 27,298 files in this table and all 18,000 close-only files matched after reattachment. The read test used a fresh client mount. Member caches were left in place.

## With and without the final fsync

| Size | Writers | With fsync, files/s | Close only, files/s |
| --- | --- | --- | --- |
| 4 KiB | 1 | 61.56 | 74.79 |
| 1 MiB | 1 | 34.93 | 41.81 |
| 4 KiB | 8 | 279.15 | 331.90 |
| 1 MiB | 8 | 134.14 | 142.16 |

| Size | Writers | Mean fsync call, ms | Change in mean file time, ms | Change in wall ms/file |
| --- | --- | --- | --- | --- |
| 4 KiB | 1 | 11.69 | 2.87 | 2.87 |
| 1 MiB | 1 | 21.96 | 4.71 | 4.71 |
| 4 KiB | 8 | 20.16 | 4.54 | 0.57 |
| 1 MiB | 8 | 49.00 | 3.26 | 0.42 |

Changes are the fsync run minus the close-only run. Mean file time averages each writer's open through close. Wall ms/file is 1,000 divided by the combined files/s, so eight writers can overlap. A direct fsync call can take longer than the added cost per file because close-only also has work to do. The differences are comparisons between single runs in the order shown.

## Method and commands

EFS `devel` at `7a1711b8fcea05ed47955c56dbe278e2334f2167`. Three private members on fcstor012, private efs-fuse mounts on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One store per member, 64 GiB quota per member. Each cell ran once with the verified binaries from L. The initial leaders of groups 0 and 2 were members 1 and 3. I moved group 2 once to member 1 and waited for all three views to agree. All three raft-status views agreed on member 1 for both groups before and after all 30 cells.

One writer completed all six sizes, then eight writers completed the first five. The close-only runs followed in the same writer order. Each writer had its own directory and created new files exclusively. It wrote 1,000 files per size through 1 MiB, 32 at 16 MiB and one above that. Each call wrote 1 MiB or the entire smaller file. Each worker began with a private random block and inserted the writer, file index and block offset in the first 24 bytes of every block. A streaming SHA-256 covered the actual bytes written. The timer around each file includes open, writes, hashing, the requested final fsync and close. I also timed fsync directly within that interval.

Each write mount detached and exited before a separate plain mount read every file to EOF. I checked all file lengths and compared each digest a second time from the saved CSVs. Each phase used a barrier and one monotonic clock on fstor007. Throughput divides total bytes or files by the time from first open to last close. The mount operations, directory preparation, log output and management commands are outside the file clocks.

These are the original driver commands on the Mac. The saved scripts for each run in [paths.md](paths.md) give the literal stage and launch commands and inline code. The run paths are single-use. Reproduction requires free ports, fresh names and tracker holds.

```sh
cd "/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextm"
python3 -Bu run.py m3 >m3.log 2>&1
```

```sh
python3 -B report3.py --publish
```
