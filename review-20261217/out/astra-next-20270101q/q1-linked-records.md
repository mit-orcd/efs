# Q1 · Why the linked records stay

`dcache_metadata_idle` at `src/client/write.c:7744–50` requires all nine ownership and activity checks to be clear. It then accepts a missing inode or generation, or requires **both** committed values to match. W below means `src/client/write.c`. The table gives the first condition that prevents removal, in evaluation order.

| Term in source order | Set at (file:line) | Cleared at (file:line) | What has to happen for it to clear |
| --- | --- | --- | --- |
| 1 · Writer owns bytes or publication | W:6743 declares the pointer. No assignment of a non-null writer in this client. `include/efs/writer_state.h:16–19` tests it. | `writer_state.c:31–41`, W:8702–05 | A matching publication succeeds and no later ranges remain. Taking an unowned entry frees its sidecar. |
| 2 · `stalled` | W:12019–23 | W:11879–85, 12101, 12307, 12358 | A stalled publication gets a matching verdict or its recovery or discard path resolves it. |
| 3 · `snapshots` | W:9319, 9833 | W:7141, 8147, 8191 | The last detached snapshot finishes, or confirmed removal rules out later publication. |
| 4 · `dirty` | W:7411 via W:8723 | W:9188, 9316, 9830, 10152, 10608 | A snapshot takes the dirty contents, or a cut or discard removes them. A concurrent write can set it again. |
| 5 · `data` | W:8713 | W:9035, 9215, 11940 | A clean body moves to the read cache, the committed span or overwrite releases it, or forced stop discards it. A newer dirty image must be retained. |
| 6 · `pin_held` | W:7080 | W:7086–90, called at W:7145, 9192, 11929, 12104, 12137 | A release must find neither a stall nor an outstanding snapshot. |
| 7 · `on_dirty` | W:7385 | W:7404, 8164 | The node leaves the dirty list. Promotion into a head resets the list links and relinks if necessary. |
| 8 · `reclaim_claimed` | W:13285 | W:7386, 7405, 13343 | The reclaim worker releases its claim, or dirty-list membership changes. |
| 9 · `present_extra` | W:8762 | W:8144, 8188, 8783 | Table insertion takes over the provisional count, or the cache entry drops it. |
| 10 · Object differs, with inode and object present | W:8721 sets inode, W:7667 installs object | W:9185, 11890, 12134, 8729, 12291 | The committed generation catches up, or the object is reset. Without both inode and generation this check is bypassed. |
| 11 · Sequence differs after object matches | W:7668 | W:9186, 11891, 12135, 12291 | The committed sequence catches up to this snapshot, or its object identity is cleared. |

## Live linked records

| Minute | Files created | Linked | Trims so far | Taken away so far | Eligible | 1 · writer | 2 · stalled | 3 · snapshots | 4 · dirty | 5 · data | 6 · pin | 7 · on_dirty | 8 · claimed | 9 · extra | 10 · object | 11 · sequence |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 5 | 113,360 | 11,751 | 2 | 34,908 | 11,748 | 0 | 0 | 3 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 10 | 223,721 | 9,951 | 9 | 122,152 | 9,938 | 0 | 0 | 8 | 0 | 5 | 0 | 0 | 0 | 0 | 0 | 0 |
| 15 | 333,478 | 14,843 | 15 | 209,389 | 14,836 | 0 | 0 | 6 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 20 | 441,222 | 2,459 | 24 | 314,053 | 2,446 | 0 | 0 | 4 | 0 | 9 | 0 | 0 | 0 | 0 | 0 | 0 |
| 25 | 547,908 | 7,044 | 30 | 401,280 | 7,038 | 0 | 0 | 3 | 0 | 3 | 0 | 0 | 0 | 0 | 0 | 0 |
| 27.5467 · stop signal | 601,258 | 17,454 | 32 | 436,165 | 17,452 | 0 | 0 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 27.5473 · drained | 601,260 | 17,454 | 32 | 436,165 | 17,454 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

## The four steps on the same mount

| Step | Linked before | After | Live bytes before | After | First blocking term after |
| --- | --- | --- | --- | --- | --- |
| a · Idle | 17,454 | 17,454 | 8,377,920 | 8,377,920 | None, all eligible |
| b · Write 64 MiB | 17,454 | 81 | 8,377,920 | 38,880 | 5 · data (1), 80 eligible |
| c · Read one byte per file | 81 | 81 | 38,880 | 38,880 | 5 · data (1), 80 eligible |
| d · Rename back | 81 | 81 | 38,880 | 38,880 | 5 · data (1), 80 eligible |

At the first ENOMEM, **no term blocked most records**, as the first scan found 17,452 of 17,454 eligible and just two blocked by snapshots.
The write path links collision records, and fsync can clear their dirty and publication state while leaving them linked and charged.
Both snapshots finished as the writers drained, idle time changed nothing, and only the 64 MiB write triggered trims, leaving 81 records through the subsequent reads and renames.
A clean linked record keeps its charge until an actual trim or drop removes it, and reuse in its bucket retains the charge.

## Method and commands

The only error was `stat` returning ENOMEM at 1652.800479 s. At that allocation failure `P1BUDGET` recorded 8,388,368 live, zero reserved and 240 bytes free. There were 8,377,920 bytes of 480-byte nodes, 1,520 bytes of 80-byte cleanup records and 8,928 bytes of 496-byte parked attributes. The remaining room could not cover another 496 bytes. The failure log records sizes in use, not the request size.

The immediate scan ended 2.599 ms after the failure. The class count agreed with the failure-time budget. The two transient blockers describe that scan. The exact predicate mix at the allocation instruction was not sampled under the budget mutex because the cache takes shard locks before the budget lock. The snapshot counts are read-only sweeps under one shard lock at a time, followed by the budget reading. The post-drain count matches the budget exactly at all five boundaries.

**What actual trims removed.** The following totals count visits, including repeat visits. Each of the 35 real trim lines reconciles to removed plus first blockers. The minute sweeps neither trim nor increment the call count.

| Calls | Examined | Removed | Writer | Stall | Snapshots | Dirty | Data | Pin | On dirty list | Claimed | Extra | Object | Sequence |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1–32 · writers | 436,405 | 436,165 | 0 | 0 | 130 | 85 | 25 | 0 | 0 | 0 | 0 | 0 | 0 |
| 33–35 · step b | 18,276 | 17,883 | 0 | 0 | 17 | 51 | 325 | 0 | 0 | 0 | 0 | 0 | 0 |

The prior pressure messages alone did not establish whether any records were removed. Here call 32 removed 17,446 entries around 58.39 seconds before the stop. The mount then ran out of room between trims. Step b encountered a 10,240-byte metadata reservation request at 8,380,800 live. Calls 33–35 removed 17,452, 127 and 304 records. The net drop was 17,373 records (8,339,040 bytes) because the large write also used new nodes. The single data blocker after step b can clear on committed body transfer or release (W:11913–45). The last three readings show counts, without tracking individual node identity.

W:8844–78 looks for an existing entry, a free head or a reusable node in that slot, then allocates and links if necessary. W:7752–65 preserves the link on reuse. W:7771–7800 removes eligible nodes on a trim. In `src/client/efs_fuse/write.c:73–107,142`, failed write admission can invoke that trim. `src/client/bufpool.c:723–39` tests the budget without trimming on its own. The parked attribute path allocates directly at `src/client/efs_fuse/delegation.c:1856`.

The P1 workload had 24 writers, one batch directory per 10,000 files per writer, 4,096 bytes, fsync, close, stat and rename without unlink. At the first ENOMEM it stopped starting new files and drained the outstanding calls. There were 601,260 completed files and renames. Steps a–d each ended with two quiet minutes. Step b wrote one file in 64 one-MiB writes followed by fsync and close. Steps c and d each completed all 10,000 names of writer 00 batch 00000 without errors.

I used commit `7a1711b8fcea05ed47955c56dbe278e2334f2167` as `erbmi1` through the shared cluster tracker. Each fresh TCP cluster had three members on fcstor012 with one store and a 64 GiB quota each. Mounts ran on fstor007. The launch scripts checked the binary hashes, free ports, new directories and run identity. The controllers ran in detached screens. Every mount detached and exited cleanly before normal shutdown of the three members. See `paths.md` for retained evidence. On Q1 I checked `efs-mgmt raft-status` on all three members before and after each interval. The views agreed and the terms and leaders matched at both ends. For budget, group 0 had member 1 (term 1) and group 2 had member 1 (term 2). Tracker samples showed E0 shared cluster on fcstor012 and Coordinator (tech lead), E0 shared cluster on fstor007.

The logging copy adds P1's size counters and a `Q1KEEP` line at each actual trim (mark −1) and at each read-only logger sweep. Mark 49 is the stop signal and 50–54 are the five boundaries. Each actual trim counts idle candidates independently of the allocator's true-branch removal counter. The source tree is `11927bc35b29ca74d020ebb7638d64b37f05b5a4`. Only logging additions appear in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextq/q1-applied.diff`.

`astra-q-build-fstor007-20270101q` · SHA-256 `3795b574313fab0bfc7efb49a1a5cb81266f225526dfca39f73aa431a51e2588` · `git diff --stat`

```text
 src/client/bufpool.c             | 54 ++++++++++++++++++++++++++++++
 src/client/efs_fuse/delegation.c |  7 ++++
 src/client/efs_fuse/main.c       |  1 +
 src/client/write.c               | 71 ++++++++++++++++++++++++++++++++++++++++
 4 files changed, 133 insertions(+)
```

From `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextq`, the watcher verifies shutdown and runs `gather.py q1 final`.

```sh
python3 -B adapt.py
python3 -B make1.py
python3 -B track.py take 'Package Q1 / linked cache trim and four follow-ups on 26500-03' cluster >q1/checkout.log
python3 -B remote.py fstor007 q1/build >q1/build.log
python3 -B remote.py fstor007 q1/buildstate >q1/buildstate.log
python3 -B accept.py q1
python3 -B makework.py
python3 -Bu launch.py q1 start >q1/start.log 2>&1
python3 -Bu watch.py q1 >q1/watch.log 2>&1
python3 -B release.py q1
python3 -B report1.py --publish
```
