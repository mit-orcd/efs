# N2 · Directory size

**From 50,000 to 100,000 names the create rate fell 42% and unlink fell 68%. CREATE_RETAINED submit rose from 2.91 to 6.90 ms and INODE_UNLINK from 1.07 to 4.24 ms. EFS starts splitting at 65,537 names, and the extra unlink time concentrated in the half of the names that now require a cross-group transaction.**

| Names | Create/s | Unlink/s | Stat/s | Slowest create request | Median ms | Slowest unlink request | Median ms |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 10,000 | 157.4 | 627.3 | 37,793.1 | SESSION / LEASE_EDGE_DEFERRED / CLOSE | 3.091 | INODE_UNLINK | 1.192 |
| 20,000 | 154.7 | 626.3 | 37,749.8 | SESSION / LEASE_EDGE_DEFERRED / CLOSE | 3.129 | INODE_UNLINK | 1.172 |
| 50,000 | 159.9 | 617.9 | 35,135.0 | SESSION / LEASE_EDGE_DEFERRED / CLOSE | 3.005 | INODE_UNLINK | 1.071 |
| 100,000 | 92.3 | 195.4 | 33,617.6 | CREATE_RETAINED / submit | 6.902 | INODE_UNLINK | 4.237 |
| 200,000 | 90.7 | 187.8 | 31,025.1 | CREATE_RETAINED / submit | 6.475 | INODE_UNLINK | 4.282 |
| 500,000 | 86.0 | 191.5 | 34,064.4 | CREATE_RETAINED / submit | 6.959 | INODE_UNLINK | 4.448 |

Tracker samples showed E0 shared cluster holds on both hosts. They identify shared use without measuring the other workloads. Both groups stayed on member 1. Each base size excludes the temporary 10,000 names. Stat drew from the base names with replacement, while the temporary names were present.

| Names | Thread name (TID) | Mean CPU % |
| --- | --- | --- |
| 10,000 | efsd (1351882) | 5.34 |
| 10,000 | efsd (1352210) | 4.02 |
| 10,000 | efsd (1352044) | 4.02 |
| 10,000 | efsd (1351926) | 4.02 |
| 10,000 | efsd (1351925) | 1.34 |
| 500,000 | efsd (1352210) | 11.98 |
| 500,000 | efsd (1351882) | 6.68 |
| 500,000 | efsd (1351926) | 5.36 |
| 500,000 | efsd (1352044) | 2.68 |
| 500,000 | efsd (1351925) | 2.68 |

Member 1 was busiest at both sizes. Its process gained 431 and 2,265 CPU ticks in the respective unlink intervals, against 174 and 1,174 for member 2 and 185 and 1,144 for member 3. All 61 threads appeared in all five snapshots at each size. The name shown by `top` was `efsd` for the ranked threads. Ties use descending thread ID. Thread 1351884 tied for fifth at 10,000 and thread 1351864 tied for fifth at 500,000.

## Where the extra work enters

- At `include/efs/common.h:41` and `src/meta/dir_layout.c:10–41`, `efs_meta_dir_note_entry` moves a local directory to SPLITTING after its entry count passes 65,536. The 50,000 probe peaked at 60,000 names. The next fill crossed the threshold. For creates, `src/server/raft_host.c:23623–23627` selects a transaction for a different group during splitting or at first lane use.
- `src/client/inode_rpc.c:4005–4006` sends INODE_UNLINK. `src/server/handler.c:1535–1544` dispatches it to `server_raft_host_unlink` in `src/server/raft_host.c:29057–29071`. `host_unlink_impl` computes the groups at 29130–29132 and 29198. At 29218–29235 a mismatch between parent and dentry groups suffices to enter `host_unlink_txn`. That function gathers the participant shards at 28907–28923, prepares at 28968 and commits at 28985–28999. The single-group path can use one proposal and wait at 29291–29294 or 29331–29333.
- During the split, `efs_meta_capture_dentry_drop` in `src/meta/meta_apply/lookup.c:163–218` selects local and hashed keys and a tombstone. Its loop checks at most two keys. The scan that grows with the pre-split directory is in background migration. `host_dir_spread_pass` in `src/server/raft_host.c:26657–26745` calls `host_dir_migrate` at 26723. At 26610 it calls `efs_meta_dir_migrate_peek` in `src/meta/dir_layout.c:130–172`. Its prefix scan at 155 skips lane-zero entries until `first_cb` finds a movable name (60–86). More old entries mean more migration work. The timing data do not isolate a cost for this scan on each unlink.

## Check by filename

`src/kv/kv_key.c:32–58` maps a local name to the parent shard. For a split or hashed directory it adds the name's lane times an odd stride. `include/efs/raft.h:82–87` maps odd and even shards to different groups. Thus an odd lane crosses groups after the switch. I calculated each lane from the exact filename and matched the C writer's index to its FUSE UNLINK by thread, order and time interval, then to the request by callback ID.

Each size had 5,000 names in each parity. At 50,000 the even and odd lane medians were 1.071 and 1.072 ms. At 100,000 they were 1.413 and 6.562 ms. At 500,000 they were 1.332 and 6.583 ms. The pooled median at large sizes lies between the two populations. Group assignment here is inferred from the source and filenames.

## Method and commands

EFS `devel` at `7a1711b8fcea05ed47955c56dbe278e2334f2167`. Three private members on fcstor012, private efs-fuse mounts on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One store per member, 64 GiB quota per member. Each cell ran once with the verified binaries from L. The initial leaders of groups 0 and 2 were members 1 and 3. I moved group 2 once to member 1 and waited for all three views to agree. All three raft-status views agreed on member 1 for both groups before and after all 24 cells. On one directory, 12 threads filled through the plain mount. The helper mount then ran 12 threads for each probe, in order of create and close, random stat and unlink. Each probe covered 10,000 calls. All opens for creation were exclusive. Rates use the earliest start to last return. The slowest type has the highest median over requests linked to callbacks, including close and release. A 1.5 s drain let deferred replies finish outside the rate interval.

The first second of unlink selected the member with the greatest increase in user plus system ticks. I checked that ranking again over the interval. Five `top -H -b -n 1 -p 1351861` samples began one second into each selected unlink, two seconds apart. The table averages the five displayed CPU percentages for each thread.

These are the original driver commands on the Mac. The saved scripts for each run in [paths.md](paths.md) give the literal stage and launch commands and inline code. The run paths are single-use. Reproduction requires free ports, fresh names and tracker holds.

```sh
cd "/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextn"
python3 -Bu run.py n2 >n2.log 2>&1
```

```sh
python3 -B source2.py
python3 -B report2.py --publish
```
