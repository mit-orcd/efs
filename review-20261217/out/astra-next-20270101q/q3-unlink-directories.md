# Q3 · Unlinks across directories

| Directories | Unlinks/s in sum | Unlinks/s per directory | Odd lane · median ms in member | Even lane · median ms in member | Peak in PREPARE | Peak in DECIDE | Peak in RESOLVE |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 187.32 | 187.32 | 6.4825 | 1.5355 | 1 | 1 | 1 |
| 4 | 425.69 | 106.42 | 12.2945 | 3.8045 | 4 | 4 | 4 |
| 12 | 794.80 | 66.23 | 17.4080 | 4.9080 | 12 | 12 | 12 |

## Odd lanes

| Directories | Stage | Median ms | 99th percentile ms |
| --- | --- | --- | --- |
| 1 | Gathering | 0.0860 | 0.1180 |
| 1 | PREPARE | 2.2100 | 6.0980 |
| 1 | DECIDE | 1.5285 | 3.3140 |
| 1 | RESOLVE | 1.2710 | 3.1700 |
| 1 | Wait for apply | 1.3185 | 2.6400 |
| 4 | Gathering | 0.0950 | 0.6100 |
| 4 | PREPARE | 4.0840 | 8.5490 |
| 4 | DECIDE | 3.6440 | 7.5850 |
| 4 | RESOLVE | 1.6500 | 4.2740 |
| 4 | Wait for apply | 2.6590 | 6.1780 |
| 12 | Gathering | 0.1390 | 3.2510 |
| 12 | PREPARE | 4.7980 | 14.9910 |
| 12 | DECIDE | 4.3890 | 13.9080 |
| 12 | RESOLVE | 1.5975 | 10.2400 |
| 12 | Wait for apply | 4.8400 | 14.2610 |

Aggregate throughput rose at each step, reaching 4.24× the single-directory rate at 12 directories.
The final apply wait had the largest increase in median time, up 3.5215 ms from 1.3185 to 4.8400 ms.
P2’s line at `src/server/raft_host.c:7371` accounts for nearly all that increase because the median time inside `host_waiter_sleep` rose by 3.5200 ms while the median remainder of the stage stayed at 0.0020 ms.

## Method and commands

I used the full 17 directories required by the disjoint assignment. Two plain mounts handled odd and even directory numbers respectively. One thread per directory created 70,000 empty files with exclusive open and close. All 17 threads overlapped. I checked all 1,190,000 successful records by thread, order and index. Both plain mounts detached before I started one helper mount on the same cluster.

I used d01, then d02–d05, then d06–d17. In each cell the same thread created and then unlinked 5,000 additional files in its directory. A barrier separated the phases. The writer used `openat(O_CREAT|O_EXCL)`, close and `unlinkat`. Each name was `x0070000-` followed by a unique seven-digit index. Total rate divides the successful unlink count by the interval from the earliest call to the last return across all threads. The intervals were 26.692621, 46.982296, 75.490303 s, excluding creation, capture tails and setup. The per-directory column divides aggregate rate by active directories.

I matched all 85,000 unlinks by thread, order and time bounds to successful FUSE callbacks and their individual `INODE_UNLINK` exchanges. Member ID and the index matched the `P2STEP` records. The filename hash at `src/kv/kv_key.c:32–58` gives 64 lanes. Each directory contributed 2,500 odd and 2,500 even names. The 42,500 odd names took the cross-group branch at `src/server/raft_host.c:29233–35` and had distinct transaction IDs. Even names used the single-group path.

R denotes `src/server/raft_host.c`. The member interval runs from the complete request to the reply send (`src/server/handler.c:474,1676–80`). The handler saves monotonic microseconds and emits its records after sending. I used P2’s five intervals. Gathering runs through participant selection and transaction ID assignment (R:28707–28932). PREPARE includes its verdicts (R:28968, 28694–97). DECIDE includes the coordinator proposal and its own apply (R:24850–70). RESOLVE is packing and submission (R:24911–25), followed by a distinct final apply wait and verdict lookup (R:24926–27, 24154–80). The whole also includes routing and cleanup. Medians are independent and percentiles use nearest rank.

Peaks count simultaneous half-open intervals on one member’s clock, ending calls before starting others at the same microsecond. No clocks across hosts were aligned. Peak unlink exchanges outstanding at the helper were 1, 4, 12. Counting from RESOLVE entry through the end of the final apply instead gives peaks of 1, 4, 12. The table uses the P2 boundary.

**Where the extra wait occurred.** After RESOLVE, each request waits for the highest submitted index in each participating group (R:24154–62). If the applied index is behind, R:7367–71 calls `host_waiter_sleep`. Its condition wait releases the mutex (`src/server/group_view.c:250,266`). I paired the sleep markers by group inside each request’s final apply interval. The median of their sum rose from 1.3170 to 2.6570 to 4.8370 ms. At 12 directories those intervals accounted for 99.95% of aggregate final apply time, and 12 requests overlapped inside the routine. This identifies the wait site. These timings alone cannot separate slower replication or application from delays in waking the waiting thread. The final wait grew 3.67×, also the largest relative increase of the five medians.

**Matching check.** The timer records the FUSE reply after the write to the kernel returns. In 10 cases that timestamp followed the application’s return by up to 5.248 µs. In every case, the callback began and the entire member exchange occurred within its matching `unlinkat`. The callback ID paired the successful reply. I retained all 85,000 observations and used the application return for throughput.

I used commit `7a1711b8fcea05ed47955c56dbe278e2334f2167` as `erbmi1` through the shared cluster tracker. Each fresh TCP cluster had three members on fcstor012 with one store and a 64 GiB quota each. Mounts ran on fstor007. The launch scripts checked the binary hashes, free ports, new directories and run identity. The controllers ran in detached screens. Every mount detached and exited cleanly before normal shutdown of the three members. See `paths.md` for retained evidence. On Q3 I checked `efs-mgmt raft-status` on all three members before and after each interval. The views agreed and the terms and leaders matched at both ends. For fill, group 0 had member 1 (term 1) and group 2 had member 1 (term 1). For dirs1, group 0 had member 1 (term 1) and group 2 had member 1 (term 1). For dirs4, group 0 had member 1 (term 1) and group 2 had member 1 (term 1). For dirs12, group 0 had member 1 (term 1) and group 2 had member 1 (term 1). Tracker samples showed E0 shared cluster holds on both hosts.

I reused the P2 logging binary unchanged, with only `P2STEP` enabled. The diff and build transcript are copies of P2’s. The L mount binary was unchanged. Its helper timer used the Q3 run name and ports.

`astra-p-build-fcstor012-20270101p` · SHA-256 `4dc107ba72b1115e9263579aab926cdd85ef4e7f89a358a55afc05baf06b6c29` · `git diff --stat`

```text
 src/server/handler.c    |   7 ++
 src/server/raft_host.c  | 170 ++++++++++++++++++++++++++++++++++++++++++++++++
 src/server/read_proof.c |  10 +++
 3 files changed, 187 insertions(+)
```

Run from `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextq`. The watcher checks completion and invokes `gather.py q3 final` after shutdown. The workload and launch scripts are retained along with the commands they ran on each host.

```sh
python3 -B prep3.py
python3 -B track.py take 'Package Q3 / split-directory unlink in 1, 4 and 12 directories on 26560-63' cluster >q3/checkout.log
python3 -Bu launch.py q3 start >q3/start.log 2>&1
python3 -Bu watch.py q3 >q3/watch.log 2>&1
python3 -B release.py q3
python3 -Bu read3.py >q3/analysis.log 2>&1
python3 -Bu checkwait.py >q3/checkwait.log 2>&1
python3 -B report3.py --publish
```
