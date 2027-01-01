# P3 · Where delegation requests wait with two leaders

| Leaders | Creates/s in sum | Requests timed | Median ms in member | Largest stage | Median ms | 99th percentile ms |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 4,062.49 | 160,318 | 9.1340 | SYNC · home apply wait | 3.5230 | 7.8140 |
| 2 | 2,773.76 | 160,377 | 65.8660 | MIRROR · get peer connection | 39.1260 | 105.3610 |

| Leaders | Stage | Median ms | Share of the whole |
| --- | --- | --- | --- |
| 1 | Home ReadIndex | 0.3400 | 4.574% |
| 1 | Read delegation row | 0.0010 | 0.011% |
| 1 | Acquire per-file table mutex | 0.0000 | 0.006% |
| 1 | Find or wait for per-file slot | 0.0000 | 0.002% |
| 1 | Reread after taking slot | 0.0000 | 0.004% |
| 1 | Check applied mirror locally | 0.0010 | 0.010% |
| 1 | MIRROR · local source proof | 0.2320 | 3.490% |
| 1 | MIRROR · local proposal | 0.3010 | 5.114% |
| 1 | MIRROR · local apply wait | 3.5000 | 38.572% |
| 1 | MIRROR · get peer connection | 0.0000 | 0.000% |
| 1 | MIRROR · send through answer | 0.0000 | 0.000% |
| 1 | MIRROR · remaining peer routing | 0.0000 | 0.000% |
| 1 | SYNC · local part of mirror proof | 0.3050 | 4.074% |
| 1 | SYNC proof · get peer connection | 0.0000 | 0.000% |
| 1 | SYNC proof · send through answer | 0.0000 | 0.000% |
| 1 | SYNC proof · remaining peer routing | 0.0000 | 0.000% |
| 1 | SYNC · home proposal | 0.3270 | 5.100% |
| 1 | SYNC · home apply wait | 3.5230 | 38.911% |
| 1 | Repeat ReadIndex on stale answer | 0.0000 | 0.000% |
| 1 | Read final delegation row | 0.0010 | 0.023% |
| 1 | Other handler, routing and reply time | 0.0090 | 0.107% |
| 2 | Home ReadIndex | 0.4060 | 1.230% |
| 2 | Read delegation row | 0.0010 | 0.002% |
| 2 | Acquire per-file table mutex | 0.0000 | <0.001% |
| 2 | Find or wait for per-file slot | 0.0000 | <0.001% |
| 2 | Reread after taking slot | 0.0000 | <0.001% |
| 2 | Check applied mirror locally | 0.0010 | 0.002% |
| 2 | MIRROR · local source proof | 0.0000 | 0.000% |
| 2 | MIRROR · local proposal | 0.0000 | 0.000% |
| 2 | MIRROR · local apply wait | 0.0000 | 0.000% |
| 2 | MIRROR · get peer connection | 39.1260 | 61.339% |
| 2 | MIRROR · send through answer | 9.7850 | 16.550% |
| 2 | MIRROR · remaining peer routing | 0.0080 | 0.026% |
| 2 | SYNC · local part of mirror proof | 0.0000 | <0.001% |
| 2 | SYNC proof · get peer connection | 8.4440 | 13.860% |
| 2 | SYNC proof · send through answer | 0.0820 | 0.464% |
| 2 | SYNC proof · remaining peer routing | 0.0050 | 0.009% |
| 2 | SYNC · home proposal | 1.4390 | 2.142% |
| 2 | SYNC · home apply wait | 2.6120 | 4.354% |
| 2 | Repeat ReadIndex on stale answer | 0.0000 | 0.000% |
| 2 | Read final delegation row | 0.0010 | 0.004% |
| 2 | Other handler, routing and reply time | 0.0100 | 0.017% |

The largest increase was getting a connection to send MIRROR, from no peer connection with one leader to 39.126 ms with two.
That wait is inside the receiving member before send, with all 32 slots already carrying exchanges at 150,550 of 159,875 starts (94.17%), while the MIRROR send through answer took 9.785 ms.
Before the home group can clear `mirror_pending`, it needs the other group to commit the revision and rights and then prove that its mirror matches.

## Method and commands

**Source path.** I traced `server_handle_conn` in `src/server/handler.c:1924–46` through `server_raft_host_submit` in `src/server/raft_host.c:19409,20007–48`. After the home ReadIndex, `host_delegation_view` at 19230–85 reads the row and coordinates helpers for that file. `host_delegation_sync` at 19189–19209 checks for an existing mirror, commits MIRROR to the other group when needed and submits SYNC at home. Each requires a source proof at 19673–19704. `host_delegation_step` at 19167–86 submits directly on a local leader or contacts the other leader. In `src/meta/delegation.c`, creation sets the pending bit at 391–97, proof compares the revision and rights at 253–71, and apply writes the mirror or clears the bit at 306–33.

**Where the wait occurs.** The member logs bracket acquiring a connection (`raft_host.c:6577–94`) separately from the exchange (6623–26). MIRROR uses the data pool and DELEG_PROOF the status pool (6403–07, 6591–93). `src/server/peer_pool.c:18–34,381–421,500–519` gives each peer 32 data and two status connections and waits on a condition variable if all slots in that class are busy. Acquisition also includes finding or opening a connection. The measured duration cannot be attributed entirely to the condition variable. I counted exchange intervals strictly spanning each acquisition start on the same member, including background delegation traffic. This gives a lower bound because the connection is held longer than the exchange. All 32 slots were visibly occupied at 94.57% of starts on member 2 and 93.76% on member 3.

The two connection acquisitions summed per request took a median 49.164 ms and 75.20% of total handler time. The two send-to-answer exchanges summed to 10.110 ms at the median. The complete MIRROR leg went from 4.255 to 50.318 ms. Remote MIRROR includes work and source proof at the peer. For SYNC the home member asks the remote group for proof, then proposes and waits for apply locally. Waiting on another helper for the same file was never observed. The per-request data also separate nested lock, quorum, disk and apply sleeps.

**Comparability.** The one-leader result was +0.064% against N4's 4,059.88 creates/s, within 10%. Two leaders reduced throughput by 31.72% here. The callback-only mount medians were 9.228 and 65.960 ms, versus 9.02 and 66.45 ms in N4. The corresponding paired medians outside the handler were 0.078 and 0.080 ms.

**Workload and coverage.** For each fresh cluster a preparation mount made one directory per writer and detached. Four helper mounts each used 12 writers to create and close 20,000 empty files with `O_CREAT|O_EXCL`. The rate divides 80,000 by time from the first open start to the last close return. I reused N4's 1.5 s tail to capture late replies. The timer on each L mount selects type 95, command 112, excluding NEXT and ATTRS. A completed exchange counts inside a callback when its FUSE ID, sending thread and entire interval match. Each cell had 160,000 requests inside RELEASE, plus 318 and 377 inside CREATE, respectively. All returned success.

I matched every member record to a mount request (215,971 with one leader and 175,264 with two), including those outside callbacks, by member, TCP source port and order, with zero unmatched. The timer's numeric check starts one byte into the inode field. I discarded the trailing generation byte and verified the remaining 56 bits against the member inode. The largest timed inode was 6,832,085, so all timed inodes fit in those bits. Member 1 served all the timed one-leader requests. Members 3 and 2 served 80,191 and 80,186 in the split cell.

**Accounting.** The nested intervals for ReadIndex use `src/server/read_proof.c:459–488`, proposal locking and durability use `raft_host.c:7743–7860`, and apply waits use `raft_host.c:7367–7380,8065`. P3STEP uses monotonic microseconds from frame receipt through the return of the send, with a per-member request ID. The handler writes its buffered lines after sending. Each time slice counts once in the stage table. A bypassed stage contributes zero and a sub-microsecond interval can round to zero. The largest stage is selected by median. Each 99th percentile uses the nearest rank. Shares divide summed stage time by summed handler time, so the shares add to 100% before rounding. The stage summary CSV also lists nested measures separately.

I used commit `7a1711b8fcea05ed47955c56dbe278e2334f2167` as `erbmi1` through the shared cluster tracker. Each fresh TCP cluster had three members on fcstor012 with one store and a 64 GiB quota each. Mounts ran on fstor007. The launch scripts checked the binary hashes, free ports, new directories and run identity. The controllers ran in detached screens. Every mount detached and exited cleanly before normal shutdown of the three members. See `paths.md` for retained evidence. On P3A I checked `efs-mgmt raft-status` on all three members before and after each interval. The views agreed and the terms and leaders matched at both ends. For s4, group 0 had member 1 (term 1) and group 2 had member 1 (term 2). Tracker samples showed E0 shared cluster on fcstor012 and Coordinator (tech lead), E0 shared cluster on fstor007. On P3B I checked `efs-mgmt raft-status` on all three members before and after each interval. The views agreed and the terms and leaders matched at both ends. For t4, group 0 had member 3 (term 1) and group 2 had member 2 (term 1). Tracker samples showed E0 shared cluster on fcstor012 and Coordinator (tech lead), E0 shared cluster on fstor007.

The logging copy of `efsd` is in `/home/erbmi1/orcd/scratch/efs/astra-p-build-fcstor012-20270101p`. Its SHA-256 is `4dc107ba72b1115e9263579aab926cdd85ef4e7f89a358a55afc05baf06b6c29`. The script unpacked Git tree `11927bc35b29ca74d020ebb7638d64b37f05b5a4` into a separate directory and checked each modified file against the pinned source before and after applying only additions. The private index supplies `git diff --stat` below. The actual diff is `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextp/p2-applied.diff`.

```text
 src/server/handler.c    |   7 ++
 src/server/raft_host.c  | 170 ++++++++++++++++++++++++++++++++++++++++++++++++
 src/server/read_proof.c |  10 +++
 3 files changed, 187 insertions(+)
```

The two cells reused this one P2 binary with just P3STEP enabled. Commands ran from `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextp`. Each watcher gathers the cell's client and server logs after shutdown.

```sh
python3 -B p3-source.py
python3 -B track.py take 'Package P3 / delegation on one and two leaders, fresh clusters 24370-73 then 24380-83' cluster >p3a/checkout.log
python3 -B adapt2.py p3a
python3 -Bu launch.py p3a start >p3a/start.log 2>&1
python3 -Bu watch.py p3a >p3a/watch.log 2>&1
python3 -Bu join3.py p3a
python3 -Bu extra3.py p3a
python3 -B adapt2.py p3b
python3 -Bu launch.py p3b start >p3b/start.log 2>&1
python3 -Bu watch.py p3b >p3b/watch.log 2>&1
python3 -B track.py release >p3b/releases.log
python3 -Bu join3.py p3b
python3 -Bu extra3.py p3b
python3 -B busy3.py
python3 -B report3.py --publish
```
