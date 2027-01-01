# O2 · The return that reached the writer

| Minute | Files present | Creates/s | Mount resident MiB | Calls with errno 12 | O2SITE lines |
| --- | --- | --- | --- | --- | --- |
| 10 | 218,082 | 353.95 | 274.75 | 0 | 0 |
| 20 | 428,346 | 341.88 | 345.03 | 0 | 0 |
| 30 | 632,235 | 331.38 | 318.41 | 0 | 0 |
| 36 | 750,484 | 326.70 | 282.09 | 1 | 3 |
| 40 | 827,768 | 320.10 | 289.07 | 0 | 0 |
| 46 | 941,837 | 310.90 | 288.45 | 7 | 21 |
| 49 | 999,374 | 320.43 | 292.28 | 4 | 12 |
| 50 | 1,018,243 | 314.60 | 282.45 | 0 | 0 |
| 60 | 1,204,210 | 312.43 | 305.03 | 0 | 0 |
| 66 | 1,313,451 | 305.25 | 305.21 | 18 | 54 |
| 70 | 1,386,394 | 303.98 | 358.12 | 0 | 0 |
| 74 | 1,459,214 | 312.77 | 301.11 | 1 | 3 |
| 80 | 1,566,168 | 287.53 | 314.99 | 0 | 0 |
| 90 | 1,744,131 | 296.22 | 332.38 | 0 | 0 |

Tracker samples showed E0 shared cluster holds on both hosts. Each row describes that individual minute. The ten-minute rows are samples, not ten-minute averages. The minute 90 boundary preceded three more completed opens during drain. The final count was 1,744,134. See `o2/minutes.csv` for all 90 intervals, including virtual memory and thread counts.

| Call | UTC · 1 Jan 2027 | O2SITE file and line | Logged values (bytes) |
| --- | --- | --- | --- |
| stat · 1 | 09:58:29.047 | bufpool.c:730 → delegation.c:1858 → support.c:1216 | tid=2671687 budget live=8388464 reserved=0 size=496 credit=0 limit=8388608<br>pending=NULL size=496 ino=3850640<br>rc=-2 expected=-2 errno=12 |
| stat · 2 | 10:07:59.348 | bufpool.c:730 → delegation.c:1858 → support.c:1216 | tid=3287803 budget live=8388176 reserved=0 size=496 credit=0 limit=8388608<br>pending=NULL size=496 ino=34809282<br>rc=-2 expected=-2 errno=12 |
| stat · 3 | 10:07:59.348 | bufpool.c:730 → delegation.c:1858 → support.c:1216 | tid=3287818 budget live=8388176 reserved=0 size=496 credit=0 limit=8388608<br>pending=NULL size=496 ino=34864250<br>rc=-2 expected=-2 errno=12 |
| rename · 4 | 10:07:59.350 | bufpool.c:730 → delegation.c:1858 → support.c:1216 | tid=3287242 budget live=8388256 reserved=0 size=496 credit=0 limit=8388608<br>pending=NULL size=496 ino=34809282<br>rc=-2 expected=-2 errno=12 |
| rename · 5 | 10:07:59.350 | bufpool.c:730 → delegation.c:1858 → support.c:1216 | tid=3286973 budget live=8388256 reserved=0 size=496 credit=0 limit=8388608<br>pending=NULL size=496 ino=34864250<br>rc=-2 expected=-2 errno=12 |
| stat · 6 | 10:07:59.362 | bufpool.c:730 → delegation.c:1858 → support.c:1216 | tid=3287491 budget live=8388176 reserved=0 size=496 credit=0 limit=8388608<br>pending=NULL size=496 ino=35001537<br>rc=-2 expected=-2 errno=12 |
| stat · 7 | 10:07:59.362 | bufpool.c:730 → delegation.c:1858 → support.c:1216 | tid=3287821 budget live=8388176 reserved=0 size=496 credit=0 limit=8388608<br>pending=NULL size=496 ino=34910608<br>rc=-2 expected=-2 errno=12 |
| stat · 8 | 10:07:59.362 | bufpool.c:730 → delegation.c:1858 → support.c:1216 | tid=3287738 budget live=8388176 reserved=0 size=496 credit=0 limit=8388608<br>pending=NULL size=496 ino=35079257<br>rc=-2 expected=-2 errno=12 |
| stat · 9 | 10:11:11.733 | bufpool.c:730 → delegation.c:1858 → support.c:1216 | tid=3493355 budget live=8388560 reserved=0 size=496 credit=0 limit=8388608<br>pending=NULL size=496 ino=3957304<br>rc=-2 expected=-2 errno=12 |
| stat · 10 | 10:11:11.733 | bufpool.c:730 → delegation.c:1858 → support.c:1216 | tid=3493548 budget live=8388480 reserved=0 size=496 credit=0 limit=8388608<br>pending=NULL size=496 ino=4336332<br>rc=-2 expected=-2 errno=12 |
| stat · 11 | 10:11:11.737 | bufpool.c:730 → delegation.c:1858 → support.c:1216 | tid=3493615 budget live=8388560 reserved=0 size=496 credit=0 limit=8388608<br>pending=NULL size=496 ino=4367021<br>rc=-2 expected=-2 errno=12 |
| rename · 12 | 10:11:11.738 | bufpool.c:730 → delegation.c:1858 → support.c:1216 | tid=3493381 budget live=8388560 reserved=0 size=496 credit=0 limit=8388608<br>pending=NULL size=496 ino=4367021<br>rc=-2 expected=-2 errno=12 |
| stat · 13 | 10:28:43.985 | bufpool.c:730 → delegation.c:2013 → support.c:1216 | tid=400951 budget live=8388576 reserved=0 size=80 credit=0 limit=8388608<br>cleanup=NULL size=80 ino=18917357<br>rc=-2 expected=-2 errno=12 |
| stat · 14 | 10:28:43.985 | bufpool.c:730 → delegation.c:2013 → support.c:1216 | tid=400953 budget live=8388576 reserved=0 size=80 credit=0 limit=8388608<br>cleanup=NULL size=80 ino=19085241<br>rc=-2 expected=-2 errno=12 |
| stat · 15 | 10:28:43.985 | bufpool.c:730 → delegation.c:2013 → support.c:1216 | tid=400676 budget live=8388576 reserved=0 size=80 credit=0 limit=8388608<br>cleanup=NULL size=80 ino=19193879<br>rc=-2 expected=-2 errno=12 |
| stat · 16 | 10:28:43.985 | bufpool.c:730 → delegation.c:2013 → support.c:1216 | tid=400947 budget live=8388576 reserved=0 size=80 credit=0 limit=8388608<br>cleanup=NULL size=80 ino=18825513<br>rc=-2 expected=-2 errno=12 |
| rename · 17 | 10:28:43.987 | bufpool.c:730 → delegation.c:2013 → support.c:1216 | tid=400947 budget live=8388576 reserved=0 size=80 credit=0 limit=8388608<br>cleanup=NULL size=80 ino=19193879<br>rc=-2 expected=-2 errno=12 |
| rename · 18 | 10:28:43.987 | bufpool.c:730 → delegation.c:2013 → support.c:1216 | tid=400805 budget live=8388576 reserved=0 size=80 credit=0 limit=8388608<br>cleanup=NULL size=80 ino=19085241<br>rc=-2 expected=-2 errno=12 |
| rename · 19 | 10:28:43.987 | bufpool.c:730 → delegation.c:2013 → support.c:1216 | tid=400953 budget live=8388576 reserved=0 size=80 credit=0 limit=8388608<br>cleanup=NULL size=80 ino=18917357<br>rc=-2 expected=-2 errno=12 |
| stat · 20 | 10:28:43.990 | bufpool.c:730 → delegation.c:1858 → support.c:1216 | tid=400953 budget live=8388576 reserved=0 size=496 credit=0 limit=8388608<br>pending=NULL size=496 ino=18888147<br>rc=-2 expected=-2 errno=12 |
| stat · 21 | 10:28:43.990 | bufpool.c:730 → delegation.c:1858 → support.c:1216 | tid=400949 budget live=8388576 reserved=0 size=496 credit=0 limit=8388608<br>pending=NULL size=496 ino=18498666<br>rc=-2 expected=-2 errno=12 |
| stat · 22 | 10:28:43.990 | bufpool.c:730 → delegation.c:1858 → support.c:1216 | tid=400956 budget live=8388576 reserved=0 size=496 credit=0 limit=8388608<br>pending=NULL size=496 ino=18821963<br>rc=-2 expected=-2 errno=12 |
| stat · 23 | 10:28:43.990 | bufpool.c:730 → delegation.c:1858 → support.c:1216 | tid=400949 budget live=8388576 reserved=0 size=496 credit=0 limit=8388608<br>pending=NULL size=496 ino=19044293<br>rc=-2 expected=-2 errno=12 |
| stat · 24 | 10:28:43.990 | bufpool.c:730 → delegation.c:1858 → support.c:1216 | tid=400953 budget live=8388576 reserved=0 size=496 credit=0 limit=8388608<br>pending=NULL size=496 ino=19037325<br>rc=-2 expected=-2 errno=12 |
| stat · 25 | 10:28:43.990 | bufpool.c:730 → delegation.c:1858 → support.c:1216 | tid=400956 budget live=8388576 reserved=0 size=496 credit=0 limit=8388608<br>pending=NULL size=496 ino=59494508<br>rc=-2 expected=-2 errno=12 |
| stat · 26 | 10:28:43.990 | bufpool.c:730 → delegation.c:1858 → support.c:1216 | tid=401034 budget live=8388576 reserved=0 size=496 credit=0 limit=8388608<br>pending=NULL size=496 ino=18665074<br>rc=-2 expected=-2 errno=12 |
| rename · 27 | 10:28:43.993 | bufpool.c:730 → delegation.c:2013 → support.c:1216 | tid=400956 budget live=8388576 reserved=0 size=80 credit=0 limit=8388608<br>cleanup=NULL size=80 ino=18821963<br>rc=-2 expected=-2 errno=12 |
| rename · 28 | 10:28:43.993 | bufpool.c:730 → delegation.c:2013 → support.c:1216 | tid=401038 budget live=8388576 reserved=0 size=80 credit=0 limit=8388608<br>cleanup=NULL size=80 ino=59494508<br>rc=-2 expected=-2 errno=12 |
| rename · 29 | 10:28:43.993 | bufpool.c:730 → delegation.c:2013 → support.c:1216 | tid=401036 budget live=8388576 reserved=0 size=80 credit=0 limit=8388608<br>cleanup=NULL size=80 ino=18498666<br>rc=-2 expected=-2 errno=12 |
| rename · 30 | 10:28:43.993 | bufpool.c:730 → delegation.c:2013 → support.c:1216 | tid=400956 budget live=8388576 reserved=0 size=80 credit=0 limit=8388608<br>cleanup=NULL size=80 ino=19044293<br>rc=-2 expected=-2 errno=12 |
| stat · 31 | 10:36:32.066 | bufpool.c:730 → delegation.c:1858 → support.c:1216 | tid=882734 budget live=8380016 reserved=8256 size=496 credit=0 limit=8388608<br>pending=NULL size=496 ino=1874982<br>rc=-2 expected=-2 errno=12 |

**The mount returned ENOMEM 31 times, 21 stats and 10 renames, after `src/client/bufpool.c:730` refused 20 pending attribute records of 496 bytes at `efs_fuse/delegation.c:1858` and 11 barrier cleanup records of 80 bytes at `:2013`. All had zero credit and only 32–432 bytes free against an 8,388,608-byte limit, so the allocator skipped calloc and `efs_fuse/support.c:1216` converted −2 to errno 12. The first failure was a stat in minute 36 with 742,269 successful opens and no unlinks, 8,388,464 bytes live and zero reserved, leaving 144 bytes for a 496-byte request.**

## What reached the mount

I matched all 31 calls to three log lines each using the caller's native thread ID and monotonic call interval, the FUSE unique ID, then the mount worker thread and event order. Every match was within one second. The last member reply was OK in each case, 30 INODE_LOOKUP and one INODE_GETATTR. Each failed callback returned −12. All ten failed renames stopped at LOOKUP, before the RENAME callback. The two unanswered helper frames in the log occurred at startup before the writer barrier. No error callback was unmatched. Table references use original source numbers under `src/client/`. The fixed site tag and repeated thread IDs are shown once per row through the column header and first value. `o2/matches.csv` uses zero-based call indices and includes the paths.

## Method and commands

The original member binaries from L ran on fcstor012. The logging mount ran on fstor007. The build was `7a1711b8fcea05ed47955c56dbe278e2334f2167`, TCP, normal login `erbmi1`, one store and 64 GiB per member. I used the local tracker with shared cluster holds. Tracker samples showed E0 shared cluster holds on both hosts. On O2 all three Raft views agreed on member 2 for both groups at the start and end and at every status sample. The terms stayed at 1 and 1. `efs-mgmt status` reported three members up throughout the samples. I repeated N3 B once on a fresh cluster. Each of 24 writers created a new batch directory every 10,000 files and used exclusive open, 4,096-byte write, fsync, close, stat and same-directory rename. The writers kept all files and continued after errors. A successful rename after a failed stat changes the pathname. Counts are completed exclusive opens at the instant the writer recorded the error. Creates/s counts write, fsync and close successes in a fixed 60 s interval. I sampled VmRSS, VmSize and Threads from the mount's own `/proc/PID/status` every minute and on errors, and queried Raft and status every ten minutes. RSS on the first error was 276.11 MiB.

I built one copy using the L environment and target in its own directory on fstor007. A private Git index recorded the archive baseline without a commit. Only conditional logging statements were added. The metadata comparison is logged inside the existing mutex, before any counters can change. The separate timing helper records the inode status byte and signed Raft result along with the callback identifiers. Full streams remain on fstor007. The measuring cluster waited idle for possible O4 reuse after I returned both O2 holds.

### git diff --stat

```text
src/client/bufpool.c             |  2 ++
 src/client/efs_fuse/delegation.c | 10 ++++++++++
 src/client/efs_fuse/find_res.c   |  2 ++
 src/client/efs_fuse/lookup.c     |  1 +
 src/client/efs_fuse/namespace.c  |  1 +
 src/client/efs_fuse/support.c    |  3 +++
 src/client/inode_rpc.c           |  2 ++
 7 files changed, 21 insertions(+)
```

```sh
cd "/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nexto"
python3 -B makebuild.py
python3 -B track.py take 'Package O / o2. Build one logging-only efs-fuse and repeat N3B 90 min. Private test cluster 24320-24323. Retain last affected mount idle for O4.' cluster
python3 -B remote.py fstor007 o2/build
python3 -B remote.py fstor007 o2/buildstate
# In the build screen, using the L make flags and libfuse 3.18.3
timeout 360 make -j4 efs-fuse
python3 -Bu launch.py o2 start >o2/start.log 2>&1
python3 -Bu watch.py o2 >o2/watch.log 2>&1
python3 -Bu gather.py o2 window >o2/gather.log 2>&1
python3 -B readout.py o2 >o2/analysis.log 2>&1
python3 -B track.py release
python3 -B report2.py --publish
```
