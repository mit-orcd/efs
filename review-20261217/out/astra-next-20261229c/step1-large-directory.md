# K633 · Large directory on 1.0.2

**The slowdown follows each directory’s own size.** On 1.0.2 the single directory went from 160.62 files/s through 65,000 entries to 79.72 over 70,001–140,000, a 50.4% fall. In the two-directory control, the batches ending at 65,000 ran at 160.60 and 155.06 files/s. The next batches fell to 84.55 and 87.62. Both crossed after the cluster already held many more than 65,536 names. This reproduces the 1.0.1 pattern.

**Write counts and time point to different costs.** The query cache had the most additional writes during the 70,000-entry create sample. The two logs accounted for all the additional fdatasync time. The old directory’s precise layout and migration backlog remain unobservable.

EFS `v1.0.2-alpha` at `4cdd730c418fd956f6159bcb3577854b9510a452`. Three `efsd` processes on fcstor012, one `efs-fuse` mount at a time on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. The only exception is the retained 1.0.1 observation in 1a. Step 1b–d used a fresh cluster on ports 24210–24212, 16 GiB quota per member, with a separate, initially empty directory for create counts.

## 1a · Retained run A on 1.0.1

Both observations succeeded. **Layout and movable entries remaining are NOTRUN** because this build exposes neither value through the ordinary interfaces checked. Nothing in the two snapshots distinguishes a completed migration from a stalled one.

| Snapshot on December 29, UTC | Inode of `large` | Layout | Entries left to move | Member log matches | Group 0 / 2 applied indexes |
|---|---:|---|---|---:|---|
| 17:40:09.026 | 1379 | NOTRUN · no state field | NOTRUN · no backlog field | 0 on all three | 1,768,515 / 1,646,511 |
| 17:50:09.155 | 1379 | NOTRUN · no state field | NOTRUN · no backlog field | 0 on all three | 1,768,515 / 1,646,511 |

I reopened `/data1/07/astra-A-20261229/n1`, `n2` and `n3` with the original `v1.0.1-alpha` binaries at `156e831bb7bdf2d3337ff3c8cca1f2d0e9835943`, ports 24280–24282, and made one new mount. This is the directory grown to 200,000 in A. The prior A4 test unlinked 10,000 names, so its expected retained size was 190,000. I did not refill or enumerate it. At each endpoint I read the directory inode, listed only `large/.efs`, and checked `efs-mgmt status`, all three `raft-status` reports and member logs. The writer was idle for 600.099918 seconds. All three members agreed on both applied indexes and commit indexes. The leaders stayed at member 1 for group 0 and member 3 for group 2 at the two checks. There was no intervening advance in the committed indexes.

* `src/mgmt/efs_mgmt.c:1745–1782` accepts only `begin`, `migrate` and `finish` for `raft-dir`. These mutate state. None was issued. The observed `.efs` names were `find`, `help`, `ls` and `stats` both times. The virtual command handlers expose no layout or migration counter (`src/client/efs_fuse/lookup.c:327–337`, `support.c:493–530`).
* The line `k164: create parent=%llu name=%s path=%s layout=%d lane_used=%d rc=%d` would identify layout during a create. It needs a test-hook build (`src/server/raft_host.c:22433–22437`). The K138 placement line also requires test-hook instrumentation. Values 0, 1 and 2 mean LOCAL, SPLITTING and HASHED (`include/efs/meta_apply.h:330–332`). No hooks were enabled.
* No existing line found gives the remaining count. `host-fault: dir migrate busy ino=%llu` only signals busy. The worker tests for movable entries and finishes on exhaustion (`src/server/raft_host.c:25321–25355`). Lane-zero entries may stay in the original range permanently (`src/meta/dir_layout.c:54–59`). An informative line would be `dir-spread ino=1379 layout=<state> remaining_movable=<count>`, counting only names whose final lane differs. That is an example of missing instrumentation, not an observation.

See `now.status`, `later.status`, `{now,later}.raft.json`, `{now,later}.messages` and `recover-n{1,2,3}.log` in the old server run and `results.jsonl` in its client run.

## 1b · Untraced creation, one writer

Each entry is files/s for the 5,000 names ending at the indicated size, computed as 5,000 divided by that batch’s elapsed seconds. Each creation is an exclusive empty-file open and close using a directory descriptor. One untraced sequence filled `large` to 140,000, then `pair1` to 60,000, `pair2` to 60,000, `pair1` to 70,000 and `pair2` to 70,000. Dashes are beyond the requested endpoints. All rates are shared-host results.

| Entries through | large | pair1 | pair2 |
| --- | ---: | ---: | ---: |
| 5,000 | 160.67 | 160.72 | 160.32 |
| 10,000 | 158.14 | 157.24 | 159.24 |
| 15,000 | 159.10 | 157.79 | 157.08 |
| 20,000 | 162.46 | 155.67 | 157.76 |
| 25,000 | 163.48 | 158.03 | 157.38 |
| 30,000 | 159.80 | 160.78 | 161.46 |
| 35,000 | 158.86 | 160.50 | 160.00 |
| 40,000 | 159.37 | 159.87 | 160.18 |
| 45,000 | 162.14 | 155.87 | 156.52 |
| 50,000 | 165.13 | 157.28 | 156.32 |
| 55,000 | 161.43 | 156.62 | 156.34 |
| 60,000 | 159.62 | 160.57 | 160.39 |
| 65,000 | 158.16 | 160.60 | 155.06 |
| 70,000 | 87.58 | 84.55 | 87.62 |
| 75,000 | 80.59 | — | — |
| 80,000 | 81.33 | — | — |
| 85,000 | 81.91 | — | — |
| 90,000 | 79.74 | — | — |
| 95,000 | 78.78 | — | — |
| 100,000 | 77.90 | — | — |
| 105,000 | 76.78 | — | — |
| 110,000 | 81.57 | — | — |
| 115,000 | 81.26 | — | — |
| 120,000 | 79.20 | — | — |
| 125,000 | 78.69 | — | — |
| 130,000 | 76.69 | — | — |
| 135,000 | 80.29 | — | — |
| 140,000 | 81.85 | — | — |

### Release comparison

| Entries | 1.0.1 run A, files/s (included batches) | 1.0.2 large, files/s |
| --- | ---: | ---: |
| 1–65,000 | 153.24 (63 × 1,000) | 160.62 |
| 65,001–70,000 | 97.75 (5 × 1,000) | 87.58 |
| 70,001–140,000 | 89.55 (68 × 1,000) | 79.72 |

The comparison divides completed files by total untraced seconds. Run A uses only fully untraced rows of `A-large-directory.csv`. It was an earlier shared-host run. Different host loads and batch boundaries limit absolute speed comparisons.

Both builds use the same size trigger. A successful increment above 65,536, ordinarily entry 65,537, changes a LOCAL row to SPLITTING. See `include/efs/common.h:41`, `src/meta/dir_layout.c:10–41` and `src/meta/meta_apply/create.c:282–286`. The 5,000-file observations locate the affected interval. The exact boundary comes from source. Neither the rates nor the trigger tell us when migration finished.

## 1c · Where the additional writes went

The measured increase on 1.0.2 is **32.6315 pwrite64 calls per create** (16.6065 → 49.2380). Of these, **25.0715** went to the query cache, including 21.3930 to derived node files and 2.4050 to temporary sort runs. The sort runs had the highest byte volume. The Raft log and KV write-ahead log added **3.7800 each**. Together those logs added 7.3470 fdatasync calls per create. The corresponding summed fdatasync time rose from 12.305 to 19.270 ms per create, up 2.993 ms in Raft and 3.971 ms in KV.

The earlier A5 difference was 19.5535 pwrite64 calls (15.9925 → 35.5460) on 1.0.1 with both leaders on one member. That trace lacked paths. Here member 2 led group 0 and followed group 2, whose leader was member 1. A single shared log covers both. The new trace locates the extra work in this run. It cannot assign those historical 19.5535 calls to files, or prove that the observed cache work recurs on every create. Group 2’s applied-index advance grew by 7,209 between windows, versus 312 for group 0.

The same `counted` directory was filled to 60,000, measured for 2,000 creates, filled to 70,000 without tracing and measured again for 2,000 creates. These are starting sizes. The differences below subtract 60,000 from 70,000 per create.

| File or directory | Δ pwrite64 | Δ bytes | Δ fdatasync | Δ fsync |
| --- | ---: | ---: | ---: | ---: |
| `mdraft/query-cache/view-V/S.d` | +21.3930 | +53281.9560 | +0.0000 | +0.0000 |
| `mdraft/kv/wal.N` | +3.7800 | +1115.1330 | +3.1855 | +0.0000 |
| `mdraft/log/raft.log` | +3.7800 | +571.6715 | +4.1615 | +0.0000 |
| `mdraft/query-cache/view-V/S.tmpP-R` | +2.4050 | +266811.8640 | +0.0000 | +0.0000 |
| `mdraft/query-cache/view-V/S.i` | +0.5475 | +5458.8640 | +0.0000 | +0.1085 |
| `mdraft/query-cache/view-V/S.r` | +0.5475 | +30387.3250 | +0.0000 | +0.1085 |
| `mdraft/query-cache/view-V/S.n` | +0.1690 | +1361.0640 | +0.0000 | +0.0000 |
| `mdraft/query-cache/view-V/S.c` | +0.0095 | +19.1800 | +0.0000 | +0.0000 |
| `mdraft/kv` | +0.0000 | +0.0000 | +0.0000 | +0.0130 |
| `mdraft/kv/MANIFEST.tmp` | +0.0000 | +0.0000 | +0.0000 | +0.0120 |
| `mdraft/kv/QUERY-REVISIONS.new` | +0.0000 | +0.0000 | +0.0000 | +0.0120 |
| `mdraft/kv/seg-0-N.sst.tmp` | +0.0000 | +0.0000 | +0.0000 | +0.0200 |
| `mdraft/kv/seg-1-N.sst.tmp` | +0.0000 | +0.0000 | +0.0000 | +0.0055 |
| **All** | +32.6315 | +359007.0575 | +7.3470 | +0.2795 |

| Pass | Group 0/2 leaders, start → end | Member (PID) | Applied Δ0 | Applied Δ2 |
| --- | --- | --- | ---: | ---: |
| create-60000-counts | 2/1 → 2/1 | 2 (3301462) | 12413 | 4373 |
| create-70000-counts | 2/1 → 2/1 | 2 (3301462) | 12725 | 11582 |

### `create-60000-counts`

| Member file or directory | pwrite64 | B written | pwrite64 s | fdatasync | fdatasync s | fsync | fsync s | Total s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `mdraft/kv/wal.N` | 8.3035 | 2063.0125 | 0.000128278 | 4.7820 | 0.005632124 | 0.0000 | 0.000000000 | 0.005760402 |
| `mdraft/log/raft.log` | 8.3030 | 818.3625 | 0.000125165 | 6.1455 | 0.006672844 | 0.0000 | 0.000000000 | 0.006798009 |
| **All** | 16.6065 | 2881.3750 | 0.000253443 | 10.9275 | 0.012304968 | 0.0000 | 0.000000000 | 0.012558411 |

### `create-70000-counts`

| Member file or directory | pwrite64 | B written | pwrite64 s | fdatasync | fdatasync s | fsync | fsync s | Total s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `mdraft/kv` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0130 | 0.000016238 | 0.000016238 |
| `mdraft/kv/MANIFEST.tmp` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0120 | 0.000014435 | 0.000014435 |
| `mdraft/kv/QUERY-REVISIONS.new` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0120 | 0.000016069 | 0.000016069 |
| `mdraft/kv/seg-0-N.sst.tmp` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0200 | 0.000058523 | 0.000058523 |
| `mdraft/kv/seg-1-N.sst.tmp` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0055 | 0.000010175 | 0.000010175 |
| `mdraft/kv/wal.N` | 12.0835 | 3178.1455 | 0.000214469 | 7.9675 | 0.009603470 | 0.0000 | 0.000000000 | 0.009817938 |
| `mdraft/log/raft.log` | 12.0830 | 1390.0340 | 0.000212345 | 10.3070 | 0.009666232 | 0.0000 | 0.000000000 | 0.009878576 |
| `mdraft/query-cache/view-V/S.c` | 0.0095 | 19.1800 | 0.000000145 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.000000145 |
| `mdraft/query-cache/view-V/S.d` | 21.3930 | 53281.9560 | 0.000274030 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.000274030 |
| `mdraft/query-cache/view-V/S.i` | 0.5475 | 5458.8640 | 0.000009356 | 0.0000 | 0.000000000 | 0.1085 | 0.000123653 | 0.000133009 |
| `mdraft/query-cache/view-V/S.n` | 0.1690 | 1361.0640 | 0.000002790 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.000002790 |
| `mdraft/query-cache/view-V/S.r` | 0.5475 | 30387.3250 | 0.000017324 | 0.0000 | 0.000000000 | 0.1085 | 0.000127702 | 0.000145026 |
| `mdraft/query-cache/view-V/S.tmpP-R` | 2.4050 | 266811.8640 | 0.000109331 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.000109331 |
| **All** | 49.2380 | 361888.4325 | 0.000839789 | 18.2745 | 0.019269701 | 0.2795 | 0.000366794 | 0.020476285 |

## 1d · Unlinks

On 1.0.2 the large-directory rate was **75.8% lower** than the small-directory rate. The earlier shared-host A4 figures were 181.37 and 595.37 unlinks/s respectively. A4 listed and statted first. This run unlinked directly after opening the directory.

The measured member went from 2.1335 to 39.3595 pwrite64 calls per unlink. Of the 37.2260 additional calls, 29.6610 went to query-cache files and 3.7825 to each log. Total sync calls rose from 1.9550 to 7.6400. Together the logs spent 2.321 ms versus 5.338 ms per unlink in fdatasync, summed across threads.

| Starting entries | Untraced seconds | unlink/s | Group 0/2 leaders, start → end |
| --- | ---: | ---: | ---: |
| 60,000 | 16.796546 | 595.36 | 2/1 → 2/1 |
| 200,000 | 69.488042 | 143.91 | 2/1 → 2/1 |

I extended `large` to 200,000 and filled a new `small` to 60,000. The large test ran first. At each size I unlinked 10,000 existing names on an untraced mount, created 10,000 different names outside the window to restore the starting count, then on a new mount traced 2,000 other original names. The delta is 200,000 minus 60,000 per unlink.

| File or directory | Δ pwrite64 | Δ bytes | Δ fdatasync | Δ fsync |
| --- | ---: | ---: | ---: | ---: |
| `mdraft/query-cache/view-V/S.d` | +25.6195 | +63829.7400 | +0.0000 | +0.0000 |
| `mdraft/kv/wal.N` | +3.7825 | +908.9940 | +2.6930 | +0.0000 |
| `mdraft/log/raft.log` | +3.7825 | +426.8230 | +2.7370 | +0.0000 |
| `mdraft/query-cache/view-V/S.tmpP-R` | +2.5580 | +287111.5680 | +0.0000 | +0.0000 |
| `mdraft/query-cache/view-V/S.i` | +0.6385 | +6622.8960 | +0.0000 | +0.1075 |
| `mdraft/query-cache/view-V/S.r` | +0.6385 | +36605.3430 | +0.0000 | +0.1075 |
| `mdraft/query-cache/view-V/S.n` | +0.1970 | +1672.0320 | +0.0000 | +0.0000 |
| `mdraft/query-cache/view-V/S.c` | +0.0095 | +19.4320 | +0.0000 | +0.0000 |
| `.` | +0.0000 | +0.0000 | +0.0000 | +0.0100 |
| `.efs-reclaim-state.tmp` | +0.0000 | +0.0000 | +0.0000 | +0.0100 |
| `meta/gc-journal` | +0.0000 | +0.0000 | +0.0000 | +0.0100 |
| `meta/gc-journal/N.seg` | +0.0000 | +0.0000 | +0.0000 | +0.0100 |
| **All** | +37.2260 | +397196.8280 | +5.4300 | +0.2550 |

| Pass | Group 0/2 leaders, start → end | Member (PID) | Applied Δ0 | Applied Δ2 |
| --- | --- | --- | ---: | ---: |
| unlink-60000-counts | 2/1 → 2/1 | 2 (3301462) | 58 | 2077 |
| unlink-200000-counts | 2/1 → 2/1 | 2 (3301462) | 2368 | 7433 |

### `unlink-60000-counts`

| Member file or directory | pwrite64 | B written | pwrite64 s | fdatasync | fdatasync s | fsync | fsync s | Total s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `.` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0015 | 0.000001701 | 0.000001701 |
| `.efs-reclaim-state.tmp` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0015 | 0.000003618 | 0.000003618 |
| `mdraft/kv/wal.N` | 1.0665 | 502.1150 | 0.000015360 | 0.9130 | 0.001295397 | 0.0000 | 0.000000000 | 0.001310757 |
| `mdraft/log/raft.log` | 1.0670 | 168.8065 | 0.000013414 | 1.0340 | 0.001025340 | 0.0000 | 0.000000000 | 0.001038754 |
| `meta/gc-journal` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0015 | 0.000000617 | 0.000000617 |
| `meta/gc-journal/N.seg` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0035 | 0.000008741 | 0.000008741 |
| **All** | 2.1335 | 670.9215 | 0.000028774 | 1.9470 | 0.002320737 | 0.0080 | 0.000014676 | 0.002364187 |

### `unlink-200000-counts`

| Member file or directory | pwrite64 | B written | pwrite64 s | fdatasync | fdatasync s | fsync | fsync s | Total s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `.` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0115 | 0.000014582 | 0.000014582 |
| `.efs-reclaim-state.tmp` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0115 | 0.000022053 | 0.000022053 |
| `mdraft/kv/wal.N` | 4.8490 | 1411.1090 | 0.000074060 | 3.6060 | 0.002521205 | 0.0000 | 0.000000000 | 0.002595265 |
| `mdraft/log/raft.log` | 4.8495 | 595.6295 | 0.000068875 | 3.7710 | 0.002816818 | 0.0000 | 0.000000000 | 0.002885693 |
| `mdraft/query-cache/view-V/S.c` | 0.0095 | 19.4320 | 0.000000137 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.000000137 |
| `mdraft/query-cache/view-V/S.d` | 25.6195 | 63829.7400 | 0.000304176 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.000304176 |
| `mdraft/query-cache/view-V/S.i` | 0.6385 | 6622.8960 | 0.000009322 | 0.0000 | 0.000000000 | 0.1075 | 0.000068064 | 0.000077387 |
| `mdraft/query-cache/view-V/S.n` | 0.1970 | 1672.0320 | 0.000002930 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.000002930 |
| `mdraft/query-cache/view-V/S.r` | 0.6385 | 36605.3430 | 0.000018308 | 0.0000 | 0.000000000 | 0.1075 | 0.000072323 | 0.000090632 |
| `mdraft/query-cache/view-V/S.tmpP-R` | 2.5580 | 287111.5680 | 0.000111026 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.000111026 |
| `meta/gc-journal` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0115 | 0.000004861 | 0.000004861 |
| `meta/gc-journal/N.seg` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0135 | 0.000019446 | 0.000019446 |
| **All** | 39.3595 | 397867.7495 | 0.000588835 | 7.3770 | 0.005338023 | 0.2630 | 0.000201329 | 0.006128187 |

## Counting and reproduction

Each trace covers one private member, selected as the group 0 leader immediately before the operation loop. Group 0 covers odd shards including the top directory's and group 2 covers even shards (`include/efs/raft.h:82–87`). The member column identifies the process sampled. A member can also perform follower work. No extrapolation to three replicas. Boundary checks use `efs-mgmt raft-status` on all three members and require agreement on the identity of each leader. They do not rule out a change and reversal within a pass.

```sh
strace -f -y -ttt -T -s 0 -e trace=pwrite64,fdatasync,fsync -o "$label.strace" -p "$member_pid"
```

Every file table divides by 2,000 completed application calls. Syscall columns without units count calls. Bytes are successful `pwrite64` returns. Syncs transfer no user data. Seconds sum the elapsed `-T` durations by syscall across all threads, including concurrent work and any maintenance in the selected process. These sums can exceed wall time. A zero is an observed absence in that category. This selection does not count other I/O interfaces or establish physical device writes.

The client waits for trace attachment to all existing threads. The member records time immediately before releasing the client and after receiving its completion. The reducer joins unfinished and resumed calls by thread, selects entries in that half-open interval, and allows 150 ms for returns. Rates use separate untraced client intervals on a monotonic clock. The trace files do not supply rates. See `member.jsonl`, `<label>.strace`, `<label>.by-file.json`, `<label>.summary.json`, `<label>-{start,end}-{1,2,3}.raft` on the server and `results.jsonl` on the client.

Paths are relative to the measured member’s `nN/` directory. Where present, `mdraft/log/raft.log` is **one log shared by both groups**. The record contains the group number. Each group does not have its own pathname. The file trace suppressed the written bytes and cannot split that file’s calls or shared flushes by logical group. For context the separate group columns show changes in the member’s applied Raft indexes across the trace boundaries. They are not syscall counts.

`mdraft/kv/wal.N` groups the metadata store’s own write-ahead log files by replacing the log ordinal with N. `seg-L-N.sst` denotes a sorted table at level L with its sequence folded into N. Bare directories are the directory descriptors used for metadata durability. Literal paths and counts are in the by-file JSON files. See `src/server/raft_host.c:16775–16800`, `src/raft/raft_disk.c:723–724`, `src/raft/raft_log.c:58–65,268–302`, `src/kv/kv_wal.c:16,120` and `src/kv/kv_lsm.c:102`.

The query cache is a local, rebuildable derivative of metadata. In `mdraft/query-cache/view-V/S.*`, V stands for the generation directory, S for the four-hex-digit shard and P/R for sort pass/run. Suffixes identify raw key/value bytes (`.r`), raw record indexes (`.i`), temporary sort runs (`.tmpP-R`), name order (`.n`), derived inode nodes (`.d`), aliases (`.a`) and the incremental change list (`.c`). See `src/meta/query_disk.c:4–9,198–210,532–533,642–645,769–785` and `src/meta/query_disk_incremental.h:41`. `MANIFEST.tmp` and `QUERY-REVISIONS.new` are metadata files in the KV directory. Absence of a pwrite64 on a file that was synced does not exclude a different write syscall on it.

Where present, `meta/gc-journal/N.seg` groups numbered garbage-collection journal segments. `.efs-reclaim-state.tmp` is the temporary reclaim state file, and `.` means the member store directory itself.

For the write workloads, `.efs-durable-epoch` is the store’s local durability record for PUTs (`src/server/store.c:1689–1700`).

Use the [run instructions and path list](paths.md) for checkout, new dated run names, binary hashes and release. The commands below identify the original cases. Wait for both exit markers, detached mounts and free ports before starting the next one.

```sh
python3 -B nextc/launch.py old start
python3 -B nextc/launch.py old status
python3 -B nextc/launch.py size start
python3 -B nextc/launch.py size status
```

Server evidence under `fcstor012:/data1/07/astra-old-20261229c/` and client evidence under `fstor007:/data1/efs/runs/astra-old-20261229c/`.

Server evidence under `fcstor012:/data1/07/astra-size-20261229c/` and client evidence under `fstor007:/data1/efs/runs/astra-size-20261229c/`.
