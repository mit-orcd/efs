# P1 · What holds the 8 MiB metadata budget?

In `src/client/`, D is `efs_fuse/delegation.c` and W is `write.c`. The line numbers are from the original tree. Sizes are bytes from `sizeof` in the measured Linux binary.

| Record | Bytes | Allocated at | Given back at | What releases it |
| --- | --- | --- | --- | --- |
| `dcache_ent` | 480 | W:8864, W:11615 | W:7788, 8169, 8198, 8871, 11592 | Trim an idle linked node under pressure, promote a successor to the fixed head, drop a matching linked entry, unwind failed insertion of a new node or release an unused append preparation. |
| `barrier_cleanup` | 80 | D:2011 | D:745, 1284, 1469, 2047, 2100, 2114 | Cancellation completes in the cleaner, shutdown drains the list, an unissued request is abandoned, local rights take over, shared observation ends, or normal completion needs no further CANCEL. A failed CANCEL can queue it again. |
| `pending_attr` | 496 | D:1856 | D:1515, 1545, 1864 | A parked lookup or getattr restarts, completes, fails, or cannot start its event worker. A retry stays queued. |
| `pending_open` | 968 | D:1825 | D:1739, 1838 | A parked open finishes, including interruption or error, or its event worker cannot start. |
| `efs_writer_state` | 3232 | No allocator call in this tree | `writer_state.c:12` | The optional state is non-null and no longer owned. This free-only path has no separate allocation here. |

## Budget during creation

| Minute | Files created | Budget live bytes | Reserved bytes | Live bytes in largest class | Record |
| --- | --- | --- | --- | --- | --- |
| 0 | 0 | 0 | 0 | 0 | None live |
| 5 | 113,002 | 5,515,296 | 0 | 5,514,720 | `dcache_ent` |
| 10 | 223,149 | 4,614,720 | 0 | 4,611,840 | `dcache_ent` |
| 15 | 332,880 | 7,108,992 | 0 | 7,104,960 | `dcache_ent` |
| 18.007 · first refusal | 397,406 | 8,388,464 | 0 | 8,380,320 | `dcache_ent` |
| 18.008 · drained | 397,413 | 8,380,320 | 0 | 8,380,320 | `dcache_ent` |

## What returned bytes?

| Step | Live bytes before | Live bytes after | Change in bytes |
| --- | --- | --- | --- |
| a · Idle 5 min | 8,380,320 | 8,380,320 | 0 |
| b · One sync, wait 2 min | 8,380,320 | 8,380,320 | 0 |
| c · Stat 10,000, wait 2 min | 8,380,320 | 8,380,320 | 0 |
| d · Unlink 40,000, wait 2 min | 8,380,320 | 8,380,320 | 0 |
| e · Reattach and list | 8,380,320 | 0 | -8,380,320 |

Heap `dcache_ent` records held 8,380,320 of the 8,380,320 live bytes after the writers stopped (17,459 records of 480 bytes each).
The net live charge averaged 21.087 bytes per completed file over 397,413 files.
Only step e reset the budget, releasing 8,380,320 bytes when the original process exited.
A linked node releases its charge when it is removed, including a pressure trim after it is clean, bodyless, unpinned, free of pending work and any publication has been acknowledged, or when a drop removes the node or moves it into the fixed head.

## Method and commands

The first ENOMEM was on `stat` at 1080.416 s. There were 9 errors including work already in flight. The totals were 397,413 successful exclusive opens, 397,413 completed writes with fsync and close, 397,406 stats and 397,411 renames. Each of 24 writers used its own batch directories, switched every 10,000 and left every file in place during the timed run. Writers stopped starting iterations at the first ENOMEM or 45 minutes and finished in-flight calls. The table counts completions through each monotonic log time. The average uses the post-drain minus initial live charge divided by completed files. It measures retention at this particular stopping point. The log contains 20 pressure messages during the run.

At the first refusal, 15 cleanup records (1,200 bytes) and 14 parked attributes (6,944 bytes) accounted for the rest, leaving just 144 bytes free. All nine errors were ENOMEM, seven on stat and two on rename. The five allocation and 17 free call sites were enumerated before checkout. The logger adjusts counters for successful allocations and non-null frees under `g_bp_mu`. A private pipe wakes only the log reader once per minute and at boundaries, including idle periods. A failed allocation also logs immediately (mark 255). Live class sums equal `g_metadata` on all 41 readings. Reservations are separate. Marks 50, 55, 62, 72, 82 and 90 bound steps a–e. I used batch 00000 of writer 00 for c and writers 01–04 for d, then listed writer 00's batch on the new process. Step e measures replacement of the mount process.

W:6727 fixes 65,536 bucket heads. W:7744–7765 tests for an idle node and can reuse it while keeping its charge. W:7771–7795 trims on pressure, called for example at `efs_fuse/write.c:107,142` when admission fails. W:11783 transfers a prepared node to the chain. The original test at `bufpool.c:729–730` adds the requested bytes less available credit to live plus reserved against 8,388,608.

I used commit `7a1711b8fcea05ed47955c56dbe278e2334f2167` as `erbmi1` through the shared cluster tracker. Each fresh TCP cluster had three members on fcstor012 with one store and a 64 GiB quota each. Mounts ran on fstor007. The launch scripts checked the binary hashes, free ports, new directories and run identity. The controllers ran in detached screens. Every mount detached and exited cleanly before normal shutdown of the three members. See `paths.md` for retained evidence. On P1 I checked `efs-mgmt raft-status` on all three members before and after each interval. The views agreed and the terms and leaders matched at both ends. For budget, group 0 had member 1 (term 1) and group 2 had member 1 (term 1). Tracker samples showed Coordinator (tech lead), E0 shared cluster on fcstor012 and Coordinator (tech lead), E0 shared cluster on fstor007.

The logging copy of `efs-fuse` is in `/home/erbmi1/orcd/scratch/efs/astra-p-build-fstor007-20270101p`. Its SHA-256 is `977daedeac8bb4770bd8b56cb9a74896c323c3d8d4b935829c76613fcef82885`. The script unpacked Git tree `11927bc35b29ca74d020ebb7638d64b37f05b5a4` into a separate directory and checked each modified file against the pinned source before and after applying only additions. The private index supplies `git diff --stat` below. The actual diff is `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextp/p1-applied.diff`.

```text
 src/client/bufpool.c             | 52 ++++++++++++++++++++++++++++++++++++++++
 src/client/efs_fuse/delegation.c |  7 ++++++
 src/client/efs_fuse/main.c       |  1 +
 src/client/write.c               |  6 +++++
 4 files changed, 66 insertions(+)
```

Run from `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextp`. The watcher collects the final logs through `gather.py p1 final`.

```sh
git -C /Users/mike/git/efs grep -n efs_buf_metadata_ 7a1711b8fcea -- src/client/ >p1/sites
python3 -B track.py take 'Package P1 / 8 MiB metadata budget and five follow-up steps, 24350-53' cluster >p1/checkout.log
python3 -B make1.py
python3 -B remote.py fstor007 p1/build >p1/build.log
python3 -B remote.py fstor007 p1/buildstate >p1/buildstate.log
python3 -B accept.py p1
python3 -B makework.py
python3 -Bu launch.py p1 start >p1/start.log 2>&1
python3 -Bu watch.py p1 >p1/watch.log 2>&1
python3 -B track.py release >p1/releases.log
python3 -B report1.py --publish
```
