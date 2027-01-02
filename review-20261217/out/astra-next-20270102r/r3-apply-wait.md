# R3 · What callers wait for during apply

| Cell | Directories | Unlinks/s in sum | Median ms wait for apply · odd lane | Group | Median host_apply calls/s | Median ms inside host_apply per second | Largest single call ms | Median wakes/s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 1 | 191.25 | 1.3200 | 0 | 309.5 | 47.1703 | 1.553763 | 5,765 |
| 1 | 1 | 191.25 | 1.3200 | 2 | 890.5 | 27.3105 | 2.085360 | 5,765 |
| 2 | 12 | 900.18 | 4.0660 | 0 | 2,591 | 185.0549 | 17.621069 | 11,618 |
| 2 | 12 | 900.18 | 4.0660 | 2 | 2,583 | 200.6222 | 11.806020 | 11,618 |

| Directories | Q3 unlinks/s | R3 unlinks/s | Q3 odd wait ms | R3 odd wait ms |
| --- | --- | --- | --- | --- |
| 1 | 187.32 | 191.25 | 1.3185 | 1.3200 |
| 12 | 794.80 | 900.18 | 4.8400 | 4.0660 |

Groups 0 and 2 spent 4.63% and 2.59% of elapsed time inside `host_apply` with one directory, rising to 18.34% and 19.54% with 12.
Across both groups, apply calls per wake rose from 0.211 to 0.438, and scans that found waiters in a group selected 1.01 on average in each group with one directory versus 2.26 and 2.32 with 12.
Even the busiest complete second at 12 directories had only 486 ms of combined apply time, which points to gaps before entries become ready for apply or waiters resume, although these counters cannot isolate the cause of those gaps.

## Method and commands

| Cell | Unlinks | Odd | Writer time s | Member | Full seconds | First second | Last second | Median final sleep ms |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 5000 | 2500 | 26.144378 | 1 | 26 | 4702044 | 4702069 | 1.3180 |
| 2 | 60000 | 30000 | 66.653630 | 1 | 66 | 4703015 | 4703080 | 4.0630 |

I used a fresh cluster for each cell and filled 17 directories in parallel on each, 70,000 exclusive creates per directory. One plain mount handled odd directory numbers and the other handled even numbers. Both detached before the helper mounted. As in Q3, cell 1 used d01 and cell 2 used d06–d17. Each active directory had one writer that created 5,000 extra names, waited at a barrier and unlinked them. I verified the 1,190,000 fill records in each cell and matched the timed unlinks by writer, order, monotonic interval, FUSE ID, RPC endpoint and filename suffix. Rate uses the first `unlinkat` entry through the last return. All 65,000 unlinks succeeded. Q3 ran on `7a1711b8fcea` with its three cells on one cluster. Here the 12-directory cell had its own fill and no earlier timed unlinks.

The `P2STEP` markers use the same boundaries as Q3. Half the names took the odd-lane transaction branch at `src/server/raft_host.c:29352`. The final wait starts when RESOLVE submission returns and ends after `host_wait_refs` (lines 25044–45). I used every odd request for that median. I also summed just the nested `host_waiter_sleep` intervals at line 7371 per request. Across hosts I compared durations only.

**Apply timing.** All three members recorded `R3APPLY`. The table uses the member leading both groups. I selected whole monotonic seconds from the first unlink arrival to the last unlink reply on that member. This excludes fill, creation, partial boundary seconds and the four-second capture tail. Every full second contributes to the medians, including zero counts. The clock starts on entry to `host_apply` at `src/server/raft_host.c:4472–75` and stops on every return, including early exits. The timer uses a cleanup attribute and preserves the function’s return value. Counts, summed milliseconds and the largest call use the second of completion. I separately split calls crossing boundaries to compute the mean share of wall time. These times include any blocking inside the call. The timer measures elapsed time inside the routine.

| Cell | Group | Mean share inside apply | Apply calls | Wake calls · shared | Apply calls/wake | Scans selecting ≥1 | Waiters selected | Selected per productive scan | Scans selecting ≥2 | Most selected |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 0 | 4.634% | 7,931 | 145,967 | 0.054 | 3,512 | 3,543 | 1.009 | 31 | 2 |
| 1 | 2 | 2.595% | 22,833 | 145,967 | 0.156 | 10,422 | 10,560 | 1.013 | 138 | 2 |
| 2 | 0 | 18.340% | 170,951 | 781,935 | 0.219 | 51,868 | 116,989 | 2.256 | 24,890 | 13 |
| 2 | 2 | 19.545% | 171,156 | 781,935 | 0.219 | 52,278 | 121,148 | 2.317 | 25,834 | 14 |

**Wake accounting.** `host_waiters_wake` at `src/server/group_view.c:340–43` has no group argument. Both rows show the same member-wide scan count, which should be counted once. The wrapper calls `host_waiters_wake_release(gv, NULL)`. I counted these separately from direct calls with a host mutex at `src/server/raft_host.c:17732`. The scan checks each waiter’s group and predicate, marks newly eligible waiters and signals the selected slots at `group_view.c:292–337`. Counting selections by group measures how many waiters each productive scan served. The calls/wake ratio alone measures apply calls per scan. A selected waiter can be waiting on a read or a change of view as well as an applied index. No overflow broadcasts or late buckets occurred in the measurement windows.

With 12 directories, group 0 had 75,308 applied-index waiter selections across 51,868 productive scans, and group 2 had 77,196 across 52,278. Even ignoring all other predicates, some scans therefore selected multiple applied-index waiters. The separate direct path ran 321,985 times during those 66 seconds. I excluded it from the requested wrapper count. The raw member lines retain both counts. The 4.066 ms final wait included a median 4.063 ms inside the sleep routine. A gap outside `host_apply` can include replication, commit, pump scheduling or wakeup delay. The logs do not time entry arrival separately.

The FUSE reply timestamp follows the write to the kernel. For two calls in cell 1 and 12 in cell 2, this timestamp came just after the writer had resumed. Every corresponding server exchange was inside its writer interval, every FUSE reply matched by unique ID, and no observation was discarded.

I ran each cell once at `5b7c4a916bc1e65c0bca1541dd390b4140358b6f` as `erbmi1` on shared hosts, with fresh three-member TCP clusters on fcstor012 and mounts on fstor007. Each member had one store and a 64 GiB quota. The tracker held both hosts for this part only. I checked `efs-mgmt raft-status` on all members before and after each phase. The table gives the leaders and terms that agreed at both ends. All mounts detached, all three members exited normally in every run, and the holds were returned.

| Run | Phase | Start UTC | End UTC | Group 0 member / term | Group 2 member / term |
| --- | --- | --- | --- | --- | --- |
| R3A | fill | 2027-01-02 08:14:24.798 | 2027-01-02 08:26:16.849 | 1 / 1 | 1 / 1 |
| R3A | dirs1 | 2027-01-02 08:26:19.924 | 2027-01-02 08:27:49.808 | 1 / 1 | 1 / 1 |
| R3B | fill | 2027-01-02 08:29:57.546 | 2027-01-02 08:41:51.334 | 1 / 1 | 1 / 1 |
| R3B | dirs12 | 2027-01-02 08:41:54.192 | 2027-01-02 08:44:40.969 | 1 / 1 | 1 / 1 |

`astra-r-build-r3-fcstor012-20270102r/efsd` · SHA-256 `2292e2960ac622ac828a47afce11bccef72ac20efcc41eb01630ee694d6b00e1` · `git diff --stat`

```text
 src/server/group_view.c |   5 +
 src/server/handler.c    |   7 ++
 src/server/raft_host.c  | 280 ++++++++++++++++++++++++++++++++++++++++++++++++
 src/server/read_proof.c |  10 ++
 4 files changed, 302 insertions(+)
```

`astra-r-build-plain-fstor007-20270102r/efs-fuse` · SHA-256 `fedd27795549e2b79569ca80d3850177614f93bee251c898597efaf5b940e952` · `git diff --stat`

```text
(empty)
```

Run from `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr`. The driver ran the two clusters sequentially, checked normal shutdown, collected results, then returned both holds. The analysis script read the finished local inventories.

```sh
python3 -B make3.py
python3 -B track.py take 'Package R3 / one and twelve directories, host_apply and waiters on 26674-85' cluster >r3a/checkout.log
python3 -Bu build.py r3 >build3.log 2>&1
bash run3.sh >run3.log 2>&1
bash collect3.sh >collect3.log 2>&1
python3 -B report3.py --publish
python3 -Bu verify.py >verify.log 2>&1
```
