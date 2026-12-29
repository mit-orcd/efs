# D2 · What changed in the large directory?

**The extra transaction work persisted through the final sample.** Large-directory creates cost 15.0675, 15.0490 and 15.1085 Raft records each at the three points. The small directory cost 8.3620. All three large samples recorded exactly 1,000 direct CREATEs for 2,000 calls and zero catalogue pwrite64 bytes. An end to the slowdown was not observed within this experiment.

**PREPARE accounts for the largest difference**, up 5.0825 per create and 3.5630 per unlink. Other changes include decisions, resolutions and retirement. In the unlink profile, additional reply waits accounted for approximately 99.0% of the elapsed-time gap.

EFS `v1.0.2-alpha`, commit `4cdd730c418fd956f6159bcb3577854b9510a452`. Three `efsd` processes on fcstor012 and one `efs-fuse` mount at a time on fstor007. Both hosts shared through tracker activity `cluster`, normal login `erbmi1`, TCP. One application thread. Every measurement below uses this configuration. I reopened the three retained C `size` stores on ports 24210–24212 with a 16 GiB quota per member. The untraced rates and the command tables below refer to separate passes. This report uses one ordinary mount and then one separate mount to enable the RPC profile. They were never mounted at the same time.

## 2a–b · Names of the additional records

The initial D comparison shows **6.7055 extra replicated records per create** and **5.1660 per unlink**. The C comparison of about 3.78 measured a change in pwrite64 calls **in each log** on different windows. Here each replicated entry is counted once at a single member, without counting its KV write or replicas. The initial sizes also differ from C’s 60k/70k create comparison.

| Call | Outer tag family | Large | Small | Large − small |
| --- | --- | ---: | ---: | ---: |
| create | Direct CREATE or UNLINK_GUARD | 0.5000 | 1.0000 | -0.5000 |
| create | PREPARE | 5.2100 | 0.1275 | +5.0825 |
| create | DECIDE and DECIDE_GUARD | 0.5700 | 0.0425 | +0.5275 |
| create | RESOLVE | 1.1400 | 0.0850 | +1.0550 |
| create | TXN_BATCH, one record per batch | 0.0005 | 0.0000 | +0.0005 |
| create | TXN_RETIRE | 0.5690 | 0.0425 | +0.5265 |
| create | SESSION | 7.0440 | 7.0445 | -0.0005 |
| create | DIR | 0.0340 | 0.0200 | +0.0140 |
| create | REAP_MULTI | 0.0000 | 0.0000 | +0.0000 |
| create | **All** | 15.0675 | 8.3620 | +6.7055 |
| unlink | Direct CREATE or UNLINK_GUARD | 0.5000 | 1.0000 | -0.5000 |
| unlink | PREPARE | 3.5885 | 0.0255 | +3.5630 |
| unlink | DECIDE and DECIDE_GUARD | 0.5295 | 0.0085 | +0.5210 |
| unlink | RESOLVE | 0.5590 | 0.0170 | +0.5420 |
| unlink | TXN_BATCH, one record per batch | 0.5000 | 0.0000 | +0.5000 |
| unlink | TXN_RETIRE | 0.5290 | 0.0085 | +0.5205 |
| unlink | SESSION | 0.0000 | 0.0000 | +0.0000 |
| unlink | DIR | 0.0140 | 0.0035 | +0.0105 |
| unlink | REAP_MULTI | 0.0110 | 0.0020 | +0.0090 |
| unlink | **All** | 6.2310 | 1.0650 | +5.1660 |

For the 2,000 large-directory creates, 1,000 direct CREATEs were observed, compared with 2,000 in the small case. The additional PREPARE commands include the parent inode change, old-name and session conditions, name and allocation changes, new inode and lease, directory sequence and lane updates, and an operation receipt. In `src/server/raft_host.c:host_create_ex` at 22746–22750 and 22783–22790, a lane in the other group takes the transaction path on first use or during SPLITTING. `host_create_txn_prepare` at 26210–26274 stages those rows. This accounts for the mix of local and transactional work. The headers alone do not identify the precise layout at any instant.

For unlink, the small sample had 2,000 direct UNLINK_GUARD records. The large sample had 1,000 of those and 1,000 DECIDE_GUARD records, with preparation and resolution work on both groups. See `host_unlink_txn_prepare` at 27646–27670, `host_ug_pack` and the conditional paths at 28003 and 28280. A batch carrying two RESOLVEs still counts as one log record.

The count includes concurrent member work. DIR/MIGRATE occurred even in the small-directory windows. `host_dir_spread_pass` and `host_dir_migrate` at 25660–25804 handle one queued leftover or finish. An inter-group move goes through `host_dir_migrate_txn` at 25551–25655 and also contributes PREPARE/DECIDE/RESOLVE records. Directory names in the table identify the writer’s target. They cannot attribute every background log record to that directory.

| Directory | Call | Command type | Group | Records per call |
| --- | --- | --- | ---: | ---: |
| large | create | `EFS_MD_CMD_PREPARE/EFS_TXN_EXCL` | 0 | 1.0000 |
| large | create | `EFS_MD_CMD_PREPARE/EFS_TXN_REDUCE` | 0 | 0.5000 |
| large | create | `EFS_MD_CMD_PREPARE/EFS_TXN_REDUCE_ADD` | 0 | 0.5700 |
| large | create | `EFS_MD_CMD_PREPARE/EFS_TXN_REDUCE_OPID` | 0 | 0.5000 |
| large | create | `EFS_MD_CMD_PREPARE/EFS_TXN_EXCL_VALUE` | 0 | 1.0700 |
| large | create | `EFS_MD_CMD_PREPARE/EFS_TXN_GUARD_VALUE` | 0 | 0.5000 |
| large | create | `EFS_MD_CMD_DECIDE` | 0 | 0.2795 |
| large | create | `EFS_MD_CMD_RESOLVE` | 0 | 0.5700 |
| large | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_LEASE_EDGE_DEFERRED` | 0 | 1.0000 |
| large | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_COLLECT` | 0 | 0.0220 |
| large | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_DELEGATE` | 0 | 0.5000 |
| large | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_DELEG_MIRROR` | 0 | 1.0000 |
| large | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_DELEG_SYNC` | 0 | 1.0000 |
| large | create | `EFS_MD_CMD_TXN_RETIRE` | 0 | 0.2795 |
| large | create | `EFS_MD_CMD_CREATE (flags 0x03)` | 2 | 0.5000 |
| large | create | `EFS_MD_CMD_PREPARE/EFS_TXN_GUARD` | 2 | 0.5000 |
| large | create | `EFS_MD_CMD_PREPARE/EFS_TXN_REDUCE_INO` | 2 | 0.5000 |
| large | create | `EFS_MD_CMD_PREPARE/EFS_TXN_EXCL_VALUE` | 2 | 0.0700 |
| large | create | `EFS_MD_CMD_DECIDE` | 2 | 0.2905 |
| large | create | `EFS_MD_CMD_RESOLVE` | 2 | 0.5700 |
| large | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_LEASE_EDGE_DEFERRED` | 2 | 1.0000 |
| large | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_COLLECT` | 2 | 0.0220 |
| large | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_DELEGATE` | 2 | 0.5000 |
| large | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_DELEG_MIRROR` | 2 | 1.0000 |
| large | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_DELEG_SYNC` | 2 | 1.0000 |
| large | create | `EFS_MD_CMD_DIR/EFS_MD_DIR_MIGRATE` | 2 | 0.0340 |
| large | create | `EFS_MD_CMD_TXN_RETIRE` | 2 | 0.2895 |
| large | create | `EFS_MD_CMD_TXN_BATCH/EFS_MD_CMD_TXN_RETIRE` | 2 | 0.0005 |
| small | create | `EFS_MD_CMD_PREPARE/EFS_TXN_REDUCE_ADD` | 0 | 0.0425 |
| small | create | `EFS_MD_CMD_PREPARE/EFS_TXN_EXCL_VALUE` | 0 | 0.0425 |
| small | create | `EFS_MD_CMD_DECIDE` | 0 | 0.0245 |
| small | create | `EFS_MD_CMD_RESOLVE` | 0 | 0.0425 |
| small | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_COLLECT` | 0 | 0.0220 |
| small | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_DELEG_MIRROR` | 0 | 2.0000 |
| small | create | `EFS_MD_CMD_TXN_RETIRE` | 0 | 0.0245 |
| small | create | `EFS_MD_CMD_CREATE (flags 0x03)` | 2 | 1.0000 |
| small | create | `EFS_MD_CMD_PREPARE/EFS_TXN_EXCL_VALUE` | 2 | 0.0425 |
| small | create | `EFS_MD_CMD_DECIDE` | 2 | 0.0180 |
| small | create | `EFS_MD_CMD_RESOLVE` | 2 | 0.0425 |
| small | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_LEASE_EDGE_DEFERRED` | 2 | 2.0000 |
| small | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_COLLECT` | 2 | 0.0225 |
| small | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_DELEGATE` | 2 | 1.0000 |
| small | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_DELEG_SYNC` | 2 | 2.0000 |
| small | create | `EFS_MD_CMD_DIR/EFS_MD_DIR_MIGRATE` | 2 | 0.0200 |
| small | create | `EFS_MD_CMD_TXN_RETIRE` | 2 | 0.0180 |
| large | unlink | `EFS_MD_CMD_PREPARE/EFS_TXN_EXCL` | 0 | 1.0000 |
| large | unlink | `EFS_MD_CMD_PREPARE/EFS_TXN_REDUCE` | 0 | 0.5000 |
| large | unlink | `EFS_MD_CMD_PREPARE/EFS_TXN_REDUCE_ADD` | 0 | 0.5295 |
| large | unlink | `EFS_MD_CMD_PREPARE/EFS_TXN_REDUCE_OPID` | 0 | 0.5000 |
| large | unlink | `EFS_MD_CMD_PREPARE/EFS_TXN_EXCL_VALUE` | 0 | 0.5295 |
| large | unlink | `EFS_MD_CMD_DECIDE` | 0 | 0.0155 |
| large | unlink | `EFS_MD_CMD_RESOLVE` | 0 | 0.0295 |
| large | unlink | `EFS_MD_CMD_REAP_MULTI` | 0 | 0.0055 |
| large | unlink | `EFS_MD_CMD_TXN_RETIRE` | 0 | 0.5150 |
| large | unlink | `EFS_MD_CMD_TXN_BATCH/EFS_MD_CMD_RESOLVE` | 0 | 0.5000 |
| large | unlink | `EFS_MD_CMD_DECIDE_GUARD` | 0 | 0.5000 |
| large | unlink | `EFS_MD_CMD_PREPARE/EFS_TXN_EXCL_VALUE` | 2 | 0.5295 |
| large | unlink | `EFS_MD_CMD_DECIDE` | 2 | 0.0140 |
| large | unlink | `EFS_MD_CMD_RESOLVE` | 2 | 0.5295 |
| large | unlink | `EFS_MD_CMD_DIR/EFS_MD_DIR_MIGRATE` | 2 | 0.0140 |
| large | unlink | `EFS_MD_CMD_REAP_MULTI` | 2 | 0.0055 |
| large | unlink | `EFS_MD_CMD_TXN_RETIRE` | 2 | 0.0140 |
| large | unlink | `EFS_MD_CMD_UNLINK_GUARD` | 2 | 0.5000 |
| small | unlink | `EFS_MD_CMD_PREPARE/EFS_TXN_REDUCE_ADD` | 0 | 0.0085 |
| small | unlink | `EFS_MD_CMD_PREPARE/EFS_TXN_EXCL_VALUE` | 0 | 0.0085 |
| small | unlink | `EFS_MD_CMD_DECIDE` | 0 | 0.0040 |
| small | unlink | `EFS_MD_CMD_RESOLVE` | 0 | 0.0085 |
| small | unlink | `EFS_MD_CMD_TXN_RETIRE` | 0 | 0.0040 |
| small | unlink | `EFS_MD_CMD_PREPARE/EFS_TXN_EXCL_VALUE` | 2 | 0.0085 |
| small | unlink | `EFS_MD_CMD_DECIDE` | 2 | 0.0045 |
| small | unlink | `EFS_MD_CMD_RESOLVE` | 2 | 0.0085 |
| small | unlink | `EFS_MD_CMD_DIR/EFS_MD_DIR_MIGRATE` | 2 | 0.0035 |
| small | unlink | `EFS_MD_CMD_REAP_MULTI` | 2 | 0.0020 |
| small | unlink | `EFS_MD_CMD_TXN_RETIRE` | 2 | 0.0045 |
| small | unlink | `EFS_MD_CMD_UNLINK_GUARD` | 2 | 1.0000 |

## 2c · After idle and further growth

| Point | Files/s · shared, untraced | Records/create | Catalogue B/create | Catalogue pwrite64 calls in 2,000 | Group 0/2 leaders start → end |
| --- | ---: | ---: | ---: | ---: | ---: |
| Large, initial | 85.51 | 15.0675 | 0.0000 | 0 | 2/2 → 2/2 |
| Large, after 30 min idle | 89.86 | 15.0490 | 0.0000 | 0 | 2/2 → 2/2 |
| Large, after 20,000 more | 83.53 | 15.1085 | 0.0000 | 0 | 2/2 → 2/2 |
| Small, initial | 151.21 | 8.3620 | 178,527.7135 | 3,698 | 2/2 → 2/2 |

The untraced application sequence included **1800.099834 s** of sleep between the two directory comparisons and the second large-directory sample. No application work or management query was sent during that interval. The 20,000 additional creates ran without tracing at **85.84 files/s on shared hosts**. At each point, 2,000 creates supplied the rate, then 2,000 different creates supplied the records and catalogue bytes. Only the count pass used `strace -f -y -ttt -T -s 0 -e trace=pwrite64` on the group 0 leader. The per-create byte figure is successful pwrite64 return bytes to paths under `mdraft/query-cache/` divided by 2,000. It includes temporary files and does not measure device traffic. Zero means no matching calls in the window.

### Later large-directory counts

The following rows are grouped by time point in order. Each subsection is a fresh 2,000-create count window.

#### After idle

| Directory | Call | Command type | Group | Records per call |
| --- | --- | --- | ---: | ---: |
| large | create | `EFS_MD_CMD_PREPARE/EFS_TXN_EXCL` | 0 | 1.0000 |
| large | create | `EFS_MD_CMD_PREPARE/EFS_TXN_REDUCE` | 0 | 0.5000 |
| large | create | `EFS_MD_CMD_PREPARE/EFS_TXN_REDUCE_ADD` | 0 | 0.5670 |
| large | create | `EFS_MD_CMD_PREPARE/EFS_TXN_REDUCE_OPID` | 0 | 0.5000 |
| large | create | `EFS_MD_CMD_PREPARE/EFS_TXN_EXCL_VALUE` | 0 | 1.0670 |
| large | create | `EFS_MD_CMD_PREPARE/EFS_TXN_GUARD_VALUE` | 0 | 0.5000 |
| large | create | `EFS_MD_CMD_DECIDE` | 0 | 0.2885 |
| large | create | `EFS_MD_CMD_RESOLVE` | 0 | 0.5670 |
| large | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_LEASE_EDGE_DEFERRED` | 0 | 1.0000 |
| large | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_COLLECT` | 0 | 0.0230 |
| large | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_DELEGATE` | 0 | 0.5000 |
| large | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_DELEG_MIRROR` | 0 | 1.0000 |
| large | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_DELEG_SYNC` | 0 | 1.0000 |
| large | create | `EFS_MD_CMD_TXN_RETIRE` | 0 | 0.2885 |
| large | create | `EFS_MD_CMD_CREATE (flags 0x03)` | 2 | 0.5000 |
| large | create | `EFS_MD_CMD_PREPARE/EFS_TXN_GUARD` | 2 | 0.5000 |
| large | create | `EFS_MD_CMD_PREPARE/EFS_TXN_REDUCE_INO` | 2 | 0.5000 |
| large | create | `EFS_MD_CMD_PREPARE/EFS_TXN_EXCL_VALUE` | 2 | 0.0670 |
| large | create | `EFS_MD_CMD_DECIDE` | 2 | 0.2785 |
| large | create | `EFS_MD_CMD_RESOLVE` | 2 | 0.5670 |
| large | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_LEASE_EDGE_DEFERRED` | 2 | 1.0000 |
| large | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_COLLECT` | 2 | 0.0240 |
| large | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_DELEGATE` | 2 | 0.5000 |
| large | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_DELEG_MIRROR` | 2 | 1.0000 |
| large | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_DELEG_SYNC` | 2 | 1.0000 |
| large | create | `EFS_MD_CMD_DIR/EFS_MD_DIR_MIGRATE` | 2 | 0.0330 |
| large | create | `EFS_MD_CMD_TXN_RETIRE` | 2 | 0.2785 |

#### After another 20,000

| Directory | Call | Command type | Group | Records per call |
| --- | --- | --- | ---: | ---: |
| large | create | `EFS_MD_CMD_PREPARE/EFS_TXN_EXCL` | 0 | 1.0010 |
| large | create | `EFS_MD_CMD_PREPARE/EFS_TXN_REDUCE` | 0 | 0.5005 |
| large | create | `EFS_MD_CMD_PREPARE/EFS_TXN_REDUCE_ADD` | 0 | 0.5705 |
| large | create | `EFS_MD_CMD_PREPARE/EFS_TXN_REDUCE_OPID` | 0 | 0.5005 |
| large | create | `EFS_MD_CMD_PREPARE/EFS_TXN_EXCL_VALUE` | 0 | 1.0710 |
| large | create | `EFS_MD_CMD_PREPARE/EFS_TXN_GUARD_VALUE` | 0 | 0.5005 |
| large | create | `EFS_MD_CMD_DECIDE` | 0 | 0.2880 |
| large | create | `EFS_MD_CMD_RESOLVE` | 0 | 0.5700 |
| large | create | `EFS_MD_CMD_DROP` | 0 | 0.0005 |
| large | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_LEASE_EDGE_DEFERRED` | 0 | 1.0000 |
| large | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_COLLECT` | 0 | 0.0385 |
| large | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_DELEGATE` | 0 | 0.5000 |
| large | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_DELEG_MIRROR` | 0 | 1.0000 |
| large | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_DELEG_SYNC` | 0 | 1.0000 |
| large | create | `EFS_MD_CMD_TXN_RETIRE` | 0 | 0.2870 |
| large | create | `EFS_MD_CMD_TXN_BATCH/EFS_MD_CMD_TXN_RETIRE` | 0 | 0.0005 |
| large | create | `EFS_MD_CMD_CREATE (flags 0x03)` | 2 | 0.5000 |
| large | create | `EFS_MD_CMD_PREPARE/EFS_TXN_GUARD` | 2 | 0.5005 |
| large | create | `EFS_MD_CMD_PREPARE/EFS_TXN_REDUCE_INO` | 2 | 0.5005 |
| large | create | `EFS_MD_CMD_PREPARE/EFS_TXN_EXCL_VALUE` | 2 | 0.0700 |
| large | create | `EFS_MD_CMD_DECIDE` | 2 | 0.2820 |
| large | create | `EFS_MD_CMD_RESOLVE` | 2 | 0.5700 |
| large | create | `EFS_MD_CMD_DROP` | 2 | 0.0005 |
| large | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_LEASE_EDGE_DEFERRED` | 2 | 1.0000 |
| large | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_COLLECT` | 2 | 0.0405 |
| large | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_DELEGATE` | 2 | 0.5000 |
| large | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_DELEG_MIRROR` | 2 | 1.0000 |
| large | create | `EFS_MD_CMD_SESSION/EFS_MD_SESS_DELEG_SYNC` | 2 | 1.0000 |
| large | create | `EFS_MD_CMD_DIR/EFS_MD_DIR_MIGRATE` | 2 | 0.0340 |
| large | create | `EFS_MD_CMD_TXN_RETIRE` | 2 | 0.2820 |

## 2d · Unlink time

**About 3.531 ms of the 3.568 ms additional profiled time was spent waiting for replies.** The residual difference was about 0.037 ms. In the large directory, roughly 98.1% of the profiled wall time was inside receive intervals, compared with 96.2% in the small directory. Timing the same workloads with the profile disabled gave 4.9821 versus 1.6689 ms per unlink.

The additional reply wait breaks down into about **2.481 ms for UNLINK**, **0.881 ms for GETATTR** and **0.168 ms for LOOKUP**. From the per-type receive counters, the respective large/small totals per application call were 3.897/1.416 ms, 0.973/0.091 ms and 0.283/0.115 ms. The endpoint probe affects only the last pair by at most 0.00021 ms per unlink. All 1,967 additional counted requests were lookups. Both windows had exactly 2,000 GETATTR and 2,000 UNLINK requests. Neither had a reported busy retry.

| Directory | Unlink/s · shared, untraced | ms/unlink · no profile | ms/unlink · profile | ms waiting for replies | ms outside reply waits | RPCs/unlink |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| large | 200.72 | 4.9821 | 5.2536 | 5.15248–5.15268 | 0.10096–0.10116 | 3.9840 |
| small | 599.20 | 1.6689 | 1.6859 | 1.62151–1.62169 | 0.06422–0.06440 | 3.0005 |

| Directory | Δ calls | Δ recv µs | Δ lookup | Δ getattr | Δ unlink | End marker µs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| large | 7969 | 10305365 | 3969 | 2000 | 2000 | 411.039 |
| small | 6002 | 3243380 | 2002 | 2000 | 2000 | 358.891 |

Both passes used 2,000 unlinks per directory, one thread and no external tracer. The first mount supplied the shared-host rate and plain time with profiling off. The second mount had `EFS_RPC_PROF=1`. Its own elapsed time and cumulative receive counters supply both terms of the split. The residual includes kernel/FUSE overhead, mount computation, scheduling, connection checkout and sends. It is an upper bound on mount-local elapsed work. **Exclusive mount CPU time is NOTRUN** because the profile measures RPC wall intervals and does not separate those components.

`src/client/inode_rpc.c:rpc_prof_add` at 180–214 updates cumulative counters and prints at most once per two seconds. At each boundary I waited 2.25 s and used a single absent-name lookup to trigger a fresh log line. The first marker is already in the starting counters. The raw deltas include the final marker, so the request column subtracts one. The wait interval subtracts between zero and the final marker’s full elapsed time. The counter measures send completion through receive completion (1463–1493, 1641), including network and server time. The reported limits cover marker uncertainty at counter precision. No server-only latency or unrelated CPU estimate is inferred.

## 2e · Catalogue trigger

`src/server/raft_host.c:host_query_thread` compares the current 4,096 metadata revision counters with the published set and calls `efs_query_catalog_build_disk_checked` for an eligible new or changed view (15934–16061). Under the ordinary successful refresh policy, `src/server/query_refresh.h:efs_query_refresh_due` checks a 256-change threshold or dirty age and the minimum interval between attempts, 60 seconds by default (40–48 and `raft_host.c:15639–15640`). A split is not a prerequisite, and the initial small-directory sample recorded 357,055,427 catalogue bytes while the initial large sample recorded none.

## Evidence and repeat conditions

| Pass | Mode | Group 0/2 start → end | Member | Δ applied 0 | Δ applied 2 |
| --- | --- | --- | ---: | ---: | ---: |
| large-base-count | catalogue | 2/2 → 2/2 | 2 | 17582 | 12553 |
| small-base-count | catalogue | 2/2 → 2/2 | 2 | 4397 | 12327 |
| large-unlink-count | commands | 2/2 → 2/2 | 2 | 9249 | 3213 |
| small-unlink-count | commands | 2/2 → 2/2 | 2 | 67 | 2063 |
| large-idle-count | catalogue | 2/2 → 2/2 | 2 | 17602 | 12496 |
| large-further-count | catalogue | 2/2 → 2/2 | 2 | 17657 | 12560 |

The count method and offsets are in [D1](step1-commands-per-call.md). Each group’s applied-index delta was checked separately. `commands` means no tracer, and `catalogue` adds just the pwrite64 trace for bytes. `<label>.strace`, `<label>.by-file.json` and `<label>.summary.json` remain in the server run. The client retains `rpc.fuse.log` and the boundary lines and elapsed times in `results.jsonl`.

The input was `fcstor012:/data1/07/astra-size-20261229c/n1`, `n2` and `n3`. From C’s completed operations the starting counts were approximately 198,000 in `large` and 58,000 in `small`. There was no initial listing. Each initial pair of create samples added 4,000 names and the command-count unlink removed the second 2,000. Later create samples grew `large` further before the timing split. Another 2,000 names were prepared in `small` to supply a distinct unlink set. Only names newly created by D were unlinked. The estimated unlink starting sizes were 228,000 and 62,000 for rates, then 226,000 and 60,000 for the profiles. The directories and log positions cannot be reset by reopening the same stores.

## Reproduce

Use the checkout, binary verification and fresh dated names in [paths.md](paths.md), then run `python3 -Bu nextd/series.py size`. This stages the drivers, starts both screens, checks that the runs ended and collects results. The actual staged input is retained locally in `nextd/size/stage-{server,client}` with the launch commands in `go-{server,client}`.

Server run `fcstor012:/data1/07/astra-size-20261229d/` contains `member.jsonl`, `<label>.entries.csv` for each command window and `<label>-{start,end}-{1,2,3}.raft`. Client run `fstor007:/data1/efs/runs/astra-size-20261229d/` contains `results.jsonl`, `run.out` and mount logs.
