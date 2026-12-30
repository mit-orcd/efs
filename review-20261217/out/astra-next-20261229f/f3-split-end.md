# F3 · End of the directory split

**The first HASHED reading was at minute 220.** The last SPLITTING reading was at minute 210. The change occurred between those probes. The next 2,000 creates took the direct path 2,000 times, with 8.0210 records per create and 145.31 files/s. E1a measured 11.9165 records per create and 84.62 files/s while SPLITTING.

| Minute | Layout value | MIGRATE so far, group 0 | Group 2 | Cross-group visits so far (estimate) |
| --- | --- | --- | --- | --- |
| 0 | 1 SPLITTING | 113 | 0 | 231 |
| 10 | 1 SPLITTING | 1,600 | 0 | 3,304 |
| 20 | 1 SPLITTING | 3,090 | 0 | 6,382 |
| 30 | 1 SPLITTING | 4,580 | 0 | 9,452 |
| 40 | 1 SPLITTING | 6,068 | 0 | 12,524 |
| 50 | 1 SPLITTING | 7,558 | 0 | 15,602 |
| 60 | 1 SPLITTING | 9,032 | 0 | 18,648 |
| 70 | 1 SPLITTING | 10,514 | 0 | 21,702 |
| 80 | 1 SPLITTING | 11,980 | 0 | 24,724 |
| 90 | 1 SPLITTING | 13,442 | 0 | 27,750 |
| 100 | 1 SPLITTING | 14,900 | 0 | 30,764 |
| 110 | 1 SPLITTING | 16,346 | 0 | 33,750 |
| 120 | 1 SPLITTING | 17,802 | 0 | 36,748 |
| 130 | 1 SPLITTING | 19,289 | 0 | 39,823 |
| 140 | 1 SPLITTING | 20,784 | 0 | 42,896 |
| 150 | 1 SPLITTING | 22,266 | 0 | 45,958 |
| 160 | 1 SPLITTING | 23,740 | 0 | 49,004 |
| 170 | 1 SPLITTING | 25,214 | 0 | 52,050 |
| 180 | 1 SPLITTING | 26,682 | 0 | 55,070 |
| 190 | 1 SPLITTING | 28,144 | 0 | 58,096 |
| 200 | 1 SPLITTING | 29,599 | 0 | 61,097 |
| 210 | 1 SPLITTING | 31,044 | 0 | 64,084 |
| 220 | 2 HASHED | 31,747 | 0 | 65,536 |

Minute zero is the 70,000th create at 03:58:04 UTC on 30 December 2026. The last probe was at 07:38:04 UTC. Counts include the fill. The 31,634 MIGRATE records after minute zero average 143.79/min through the first HASHED probe, including any idle time after completion. The final interval contained one DIR/FINISH record. The totals of 31,747 MIGRATE records and 65,536 estimated cross-group visits match E1c's projection for the original names. Visits count prepare records, so one crossing normally contributes two visits and a retry can contribute more.

## Two windows of 2,000 creates

| Window ending at | Direct creates | Transaction creates | Layout printed | Lanes used (calls with prior use) | Records/create | MIGRATE/create | Files/s |
| --- | --- | --- | --- | --- | --- | --- | --- |
| E1a · 70,000 | 1,001 | 999 | 1 SPLITTING × 2000 | 64 (2,000 calls) | 11.9165 | 0.0270 | 84.62 |
| F3 · 72,022 | 2,000 | 0 | 2 HASHED × 2000 | 64 (2,000 calls) | 8.0210 | 0.0000 | 145.31 |

The F3 window ran from name `f0070023` through `f0072022` in 13.763472 seconds. The hook recorded 1,000 `one-group`, 1,000 `captured` and 0 `hashed-txn` paths. Both of the first two are direct. I counted 16,042 physical entries, 8,019 in group 0 and 8,023 in group 2. The records comprise 2,000 CREATEs and 14,042 session records. Each group applied 1,000 CREATEs. The probe and its preceding interval were excluded. The rate was 1.72 times E1a's rate, with 32.7% fewer physical records per create.

The comparison uses [E1a's retained 68,001–70,000 window](../astra-next-20261229e/step1-directory-split.md) on the same shared hosts, TCP, tag `v1.0.2-alpha`, commit `4cdd730c418fd956f6159bcb3577854b9510a452`. E1a had leaders 1/2 for groups 0/2. F3 had 3/3 at all sample endpoints. The versions, placement of leaders, directory size and background work differ, so the rate comparison alone cannot isolate the effect of layout.

On a lane in the other group, SPLITTING or first use calls for a transaction. HASHED permits a direct create on a previously used lane. See `src/server/raft_host.c` `host_create_ex` lines 22746–22750 and 22783–22802. The lane count uses distinct lanes with the prior-use bit set in the window, computed using `src/kv/kv_key.c` `efs_kv_dir_lane` 41–51.

## Method and commands

EFS `v1.0.3-alpha` at `cb0b11071875293ca12c922ddaca019176bfc16a`. Three private members on fcstor012, private efs-fuse mounts on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One store per member, 16 GiB quota per member. Each case ran once. Member ports 24270–24272. This separate cluster ran beside the other measurements. F3 used the same test-hook target as E1, built at the package F tag. All three members had `EFS_FAULT_CREATE_HOLD_PROPOSE_FILE` pointing at an absent path in the private run directory to enable the k164 log line without holding proposals. See `src/server/raft_host.c` lines 22876–22880 and `host_fault_hold_file` 23874–23880. Layout values are defined in `include/efs/meta_apply.h` 330–332.

One thread filled `large` with empty names `f0000001` through `f0070000` in 465.047 seconds. With the directory descriptor still open, it slept until each 10-minute deadline, created and closed one new file, then requested the member sample. No other application I/O ran on that mount during the watch. The reader matched each successful k164 line across all three logs. The layout is the one used by that create. The subsequent management snapshots give slightly later record boundaries.

Each group contributes one copy of its physical Raft entries at member 1, including concurrent maintenance. I used disjoint intervals from the baseline before the fill, checking index continuity through each applied index. A batch counts once. DIR/MIGRATE is 11/2 and DIR/FINISH is 11/3. The parent is inode 2781, group 0. Cross-group visits use parent-group PREPARE/EXCL_VALUE (5/7) in this create-only workload. A value prepare shows a visit. It cannot by itself prove that a move committed. See `include/efs/meta_cmd.h` 116 and 296–299, `include/efs/txn.h` 54, and `src/server/raft_host.c` `host_dir_migrate_txn` 25569–25656, `host_dir_migrate` 25660–25718 and `host_create_txn_prepare` 26210–26257. The finish check is in `src/meta/dir_layout.c` `efs_meta_dir_finish_hashed` 299–341.

These are the original driver commands on the Mac. The four saved scripts per run in [paths.md](paths.md) give the literal stage and launch commands and inline code. The run paths are single-use. Reproduction requires free ports, fresh names and tracker holds.

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the
python3 -Bu nextf/series.py split >nextf/split.log 2>&1
```

The test-hook build command was `make -j4 efsd efs-mgmt tests/faults/efsd`. The saved server and client scripts include the environment, `efs-mgmt raft-status` calls, open flags and log reader. The local table command was `python3 -B nextf/report3.py`.
