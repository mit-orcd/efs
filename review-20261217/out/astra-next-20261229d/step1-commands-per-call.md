# D1 · Which replicated commands does one call cost?

**Create and close averaged 8.0090 records.** One created the name and inode, and 6.9955 tracked open-file state. The split run recorded 4.0005 per exclusive open and 3.9620 per close. **Mkdir averaged 1.0005**, with no lease or delegation entries.

**The rename window averaged six prepares, one decision, one resolution and one retirement per call.** The remaining 0.0110 was concurrent packer indexing. Each pwrite plus fsync had exactly one PUT ticket admission, one publication and one settlement. Append averaged 9.4090 here. The earlier 10.5 was a different window, with no type breakdown.

EFS `v1.0.2-alpha`, commit `4cdd730c418fd956f6159bcb3577854b9510a452`. Three `efsd` processes on fcstor012 and one `efs-fuse` mount at a time on fstor007. Both hosts shared through tracker activity `cluster`, normal login `erbmi1`, TCP. One application thread. Every measurement below uses this configuration. This step used a fresh 16 GiB-per-member cluster, ports 24200–24202. **No tracer or profiling switch** was active. Each row below is one 2,000-operation window, including each half of the split run. Member 1 led groups 0 and 2 at both boundaries of every window.

## Summary · replicated records per application call

| Call | Commands per call | Name or inode itself | Open-file state | Data placement | Other |
| --- | ---: | ---: | ---: | ---: | ---: |
| Create and close | 8.0090 | 1.0000 | 6.9955 | 0.0000 | 0.0135 |
| Same-directory rename | 9.0110 | 5.0000 | 0.0000 | 0.0000 | 4.0110 |
| 4 KiB O_APPEND write | 9.4090 | 0.1870 | 0.0000 | 0.1240 | 9.0980 |
| 4 KiB pwrite + fsync | 3.1160 | 0.0000 | 0.0015 | 3.0310 | 0.0835 |
| Unlink | 1.0025 | 1.0000 | 0.0000 | 0.0000 | 0.0025 |
| Mkdir | 1.0005 | 1.0000 | 0.0000 | 0.0000 | 0.0005 |
| Exclusive open, held | 4.0005 | 1.0000 | 2.9995 | 0.0000 | 0.0010 |
| Close held descriptors | 3.9620 | 0.0000 | 3.9125 | 0.0000 | 0.0495 |

These are physical Raft entries, one copy each, including maintenance in the interval. Each record is counted once by its primary purpose. Name/inode covers direct changes, directory and inode deltas, rename name intents and explicitly tagged append bookkeeping. Open-file state covers lease edges, delegations, mirrors, synchronization and close cleanup. Data placement covers lane activation/bootstrap, PUT tickets and mapping publication. Other includes transaction coordination, generic intents and conditions with no row identified by the tag, session admission, receipt maintenance, packer and garbage collection. A compound CREATE counts in the first column even when its flags also admit a session or mark pending ownership.

The operation-specific source mappings include `host_rename_txn_prepare` (30076, 30093) calling `host_dent_drop_prep` (25819–25838) for the source and preparing the target. For append, `host_append_image_payload` (24673–24687) selects a condition for an unchanged owner row and an exclusive intent for a changed image. `host_append_reserve_prepare` sends leading intents separately and groups the remainder by Raft group. `host_append_reserve_decide` and `host_append_reserve_resolve` (24812–24849) drive the later phases. The tag does not resolve every key inside those batches.

For append, **7.9910** records per write were transaction records, including batches, and 1.0395 were session receipt collection. All 62 admissions, 62 publications and 62 settlements were inside the write window. The final fsync and close were outside. For rename, the five name/inode records are two conditional name changes, two inode deltas and a directory sequence change. The operation receipt accounts for the sixth prepare.

## Per-call tables

The proposal column names the source site that prepares, requests or submits this type. `raft_host.c` and `packer.c` are under `src/server/`, `inode_rpc.c` under `src/client/` and `session_revoke.c` under `src/common/`. The common Raft proposal is `src/server/raft_host.c:host_propose_impl` at line 7511. These are source mappings. A tag alone cannot identify a unique live call stack, distinguish every transaction’s logical target, or assign asynchronous maintenance to one particular application call. Missing types in a complete window have count zero.

### Create and close · create

| Command type | Group | Records per call | Proposed by (file:function, line) | What it stores |
| --- | --- | --- | --- | --- |
| `EFS_MD_CMD_CREATE (flags 0x03)` | 0 | 1.0000 | `raft_host.c:host_create_ex 22800` | New inode and name, parent change, operation receipt and pending ownership flag. |
| `EFS_MD_CMD_SESSION/EFS_MD_SESS_LEASE_EDGE_DEFERRED` | 0 | 1.9985 | `inode_rpc.c:efs_client_rpc_lease_edge 2936` | Lease or pending-owner transition, its receipt and any deferred close obligation. |
| `EFS_MD_CMD_SESSION/EFS_MD_SESS_REGISTER_ESTABLISH` | 0 | 0.0005 | `raft_host.c:host_namespace_session_prepare 22191–22211` | Register and establish a shard together. |
| `EFS_MD_CMD_SESSION/EFS_MD_SESS_DELEGATE` | 0 | 0.9995 | `inode_rpc.c:delegation_submit 5914` | Update inode delegation ownership and generation. |
| `EFS_MD_CMD_SESSION/EFS_MD_SESS_DELEG_SYNC` | 0 | 1.9985 | `raft_host.c:host_delegation_sync 18625–18626` | Record on the home group that the mirror is synchronized. |
| `EFS_MD_CMD_PACK_INDEX` | 0 | 0.0065 | `packer.c:pk_index_flush 1550` | Store packer candidates and scan progress. |
| `EFS_MD_CMD_SESSION/EFS_MD_SESS_DELEG_MIRROR` | 2 | 1.9990 | `raft_host.c:host_delegation_sync 18619–18621` | Mirror delegation state into the other group. |
| `EFS_MD_CMD_PACK_INDEX` | 2 | 0.0065 | `packer.c:pk_index_flush 1550` | Store packer candidates and scan progress. |

### Same-directory rename · rename

| Command type | Group | Records per call | Proposed by (file:function, line) | What it stores |
| --- | --- | --- | --- | --- |
| `EFS_MD_CMD_PREPARE/EFS_TXN_REDUCE_INO` | 0 | 2.0000 | `raft_host.c:host_rename_txn_prepare 30124–30134` | Deltas to the parent and renamed inode rows. |
| `EFS_MD_CMD_PREPARE/EFS_TXN_REDUCE_ADD` | 0 | 1.0000 | `raft_host.c:host_prep_dseq_bump 24429` | Increment the directory sequence witness. |
| `EFS_MD_CMD_PREPARE/EFS_TXN_REDUCE_OPID` | 0 | 1.0000 | `raft_host.c:host_prep_opid 24464` | Prepare the operation ID, reply and acknowledgment window. |
| `EFS_MD_CMD_PREPARE/EFS_TXN_EXCL_VALUE` | 0 | 2.0000 | `raft_host.c:host_rename_txn_prepare 30044–30180` | Conditional name-row changes for the source and target. |
| `EFS_MD_CMD_DECIDE` | 0 | 1.0000 | `raft_host.c:host_txn_commit_ex 23971` | Record the coordinator decision and participant list. |
| `EFS_MD_CMD_RESOLVE` | 0 | 1.0000 | `raft_host.c:host_txn_commit_ex 24024` | Apply the decision and clear one participant’s intents. |
| `EFS_MD_CMD_PACK_INDEX` | 0 | 0.0055 | `packer.c:pk_index_flush 1550` | Store packer candidates and scan progress. |
| `EFS_MD_CMD_TXN_RETIRE` | 0 | 1.0000 | `raft_host.c:host_txn_retire 12231` | Retire a transaction after participants resolved it. |
| `EFS_MD_CMD_PACK_INDEX` | 2 | 0.0055 | `packer.c:pk_index_flush 1550` | Store packer candidates and scan progress. |

### 4 KiB O_APPEND write · append

| Command type | Group | Records per call | Proposed by (file:function, line) | What it stores |
| --- | --- | --- | --- | --- |
| `EFS_MD_CMD_PREPARE/EFS_TXN_EXCL_VALUE` | 0 | 0.0310 | `raft_host.c:host_append_prepare_ref 24688–24699` | Conditional exclusive intent with an exact prior value and replacement or deletion. |
| `EFS_MD_CMD_PREPARE/EFS_TXN_GUARD_VALUE` | 0 | 0.0310 | `raft_host.c:host_append_prepare_ref 24688–24699` | Protect an unchanged owner row by matching its exact prior value. |
| `EFS_MD_CMD_PREPARE/EFS_TXN_EXCL_VALUE_ONCE` | 0 | 0.9680 | `raft_host.c:host_append_prepare_ref 24688–24699` | Conditional exclusive intent with an exact prior value and replacement or deletion. Refuses obsolete replays. |
| `EFS_MD_CMD_PREPARE/EFS_TXN_GUARD_VALUE_ONCE` | 0 | 0.9680 | `raft_host.c:host_append_prepare_ref 24688–24699` | Protect an unchanged owner row by matching its exact prior value. Refuses obsolete replays. |
| `EFS_MD_CMD_DECIDE` | 0 | 0.9835 | `raft_host.c:host_resize_decide 24539–24545, pack_decide 8914` | Record the coordinator decision and participant list. |
| `EFS_MD_CMD_RESOLVE` | 0 | 0.0170 | `raft_host.c:host_resize_resolve_at 24619–24638, pack_resolve 8941` | Apply the decision and clear one participant’s intents. |
| `EFS_MD_CMD_SESSION/EFS_MD_SESS_REGISTER` | 0 | 0.0155 | `inode_rpc.c:efs_client_rpc_publication_session 3156–3167` | Register a participant shard in the owner session. |
| `EFS_MD_CMD_SESSION/EFS_MD_SESS_REGISTER_ESTABLISH` | 0 | 0.0150 | `inode_rpc.c:efs_client_rpc_publication_session 3156–3167` | Register and establish a shard together. |
| `EFS_MD_CMD_SESSION/EFS_MD_SESS_COLLECT` | 0 | 0.5590 | `session_revoke.c:efs_session_collect_sweep 428` | Advance the acknowledgment floor and collect covered receipts. |
| `EFS_MD_CMD_ACTIVATE_LANE` | 0 | 0.0155 | `raft_host.c:host_pub_pack_inner 31628` | Set the inode’s active lane mask for publication. |
| `EFS_MD_CMD_PUT_TICKET_ADMIT` | 0 | 0.0155 | `inode_rpc.c:rpc_put_ticket 3499` | Record the PUT ticket and pending placement intent. |
| `EFS_MD_CMD_REPORT_PUBLISH` | 0 | 0.0155 | `raft_host.c:host_pub_batch_propose 32167` | Publish the ticketed chunk mapping and lane update. |
| `EFS_MD_CMD_PUT_TICKET_SETTLE` | 0 | 0.0155 | `inode_rpc.c:rpc_put_ticket 3500` | Settle the ticket and retire its stream head when eligible. |
| `EFS_MD_CMD_APPEND_CATCHUP` | 0 | 0.0310 | `raft_host.c:host_resolve_caught_up 31342` | Bring append reservations up to the published end of file. |
| `EFS_MD_CMD_APPEND_ATOMIC` | 0 | 0.0320 | `raft_host.c:host_append_execute_atomic 25016` | Apply an append reservation image within one shard. |
| `EFS_MD_CMD_PACK_INDEX` | 0 | 0.0105 | `packer.c:pk_index_flush 1550` | Store packer candidates and scan progress. |
| `EFS_MD_CMD_TXN_RETIRE` | 0 | 0.9835 | `raft_host.c:host_txn_retire 12231` | Retire a transaction after participants resolved it. |
| `EFS_MD_CMD_TXN_BATCH/EFS_MD_CMD_PREPARE` | 0 | 0.9990 | `raft_host.c:host_append_reserve_prepare 24803–24808` | One group’s batch of participant preparation intents. 38,078 embedded commands across this row. |
| `EFS_MD_CMD_TXN_BATCH/EFS_MD_CMD_RESOLVE` | 0 | 0.9820 | `raft_host.c:host_txn_batch_add 23831–23849` | One group’s batch of participant resolutions. 32,174 embedded commands across this row. |
| `EFS_MD_CMD_APPEND_PRUNE_ATOMIC` | 0 | 0.1240 | `raft_host.c:host_append_transaction 25190` | Prune completed append reservations, up to eight per record. |
| `EFS_MD_CMD_PREPARE/EFS_TXN_EXCL_VALUE` | 2 | 0.0010 | `raft_host.c:host_append_prepare_ref 24688–24699` | Conditional exclusive intent with an exact prior value and replacement or deletion. |
| `EFS_MD_CMD_PREPARE/EFS_TXN_EXCL_VALUE_ONCE` | 2 | 0.0320 | `raft_host.c:host_append_prepare_ref 24688–24699` | Conditional exclusive intent with an exact prior value and replacement or deletion. Refuses obsolete replays. |
| `EFS_MD_CMD_DECIDE` | 2 | 0.0155 | `raft_host.c:host_resize_decide 24539–24545, pack_decide 8914` | Record the coordinator decision and participant list. |
| `EFS_MD_CMD_RESOLVE` | 2 | 0.0330 | `raft_host.c:host_resize_resolve_at 24619–24638, pack_resolve 8941` | Apply the decision and clear one participant’s intents. |
| `EFS_MD_CMD_SESSION/EFS_MD_SESS_ESTABLISH` | 2 | 0.0155 | `inode_rpc.c:efs_client_rpc_publication_session 3156–3167` | Establish the epoch on the participant shard. |
| `EFS_MD_CMD_SESSION/EFS_MD_SESS_COLLECT` | 2 | 0.4805 | `session_revoke.c:efs_session_collect_sweep 428` | Advance the acknowledgment floor and collect covered receipts. |
| `EFS_MD_CMD_PUT_TICKET_ADMIT` | 2 | 0.0155 | `inode_rpc.c:rpc_put_ticket 3499` | Record the PUT ticket and pending placement intent. |
| `EFS_MD_CMD_REPORT_PUBLISH` | 2 | 0.0155 | `raft_host.c:host_pub_batch_propose 32167` | Publish the ticketed chunk mapping and lane update. |
| `EFS_MD_CMD_PUT_TICKET_SETTLE` | 2 | 0.0155 | `inode_rpc.c:rpc_put_ticket 3500` | Settle the ticket and retire its stream head when eligible. |
| `EFS_MD_CMD_PACK_INDEX` | 2 | 0.0110 | `packer.c:pk_index_flush 1550` | Store packer candidates and scan progress. |
| `EFS_MD_CMD_BOOTSTRAP_LANE` | 2 | 0.0155 | `raft_host.c:host_bootstrap_lane 8831` | Initialize a lane’s authority and state. |
| `EFS_MD_CMD_TXN_RETIRE` | 2 | 0.0155 | `raft_host.c:host_txn_retire 12231` | Retire a transaction after participants resolved it. |
| `EFS_MD_CMD_TXN_BATCH/EFS_MD_CMD_PREPARE` | 2 | 0.9655 | `raft_host.c:host_append_reserve_prepare 24803–24808` | One group’s batch of participant preparation intents. 31,151 embedded commands across this row. |
| `EFS_MD_CMD_TXN_BATCH/EFS_MD_CMD_RESOLVE` | 2 | 0.9655 | `raft_host.c:host_txn_batch_add 23831–23849` | One group’s batch of participant resolutions. 31,151 embedded commands across this row. |

### 4 KiB pwrite + fsync · fsync

| Command type | Group | Records per call | Proposed by (file:function, line) | What it stores |
| --- | --- | --- | --- | --- |
| `EFS_MD_CMD_PREPARE/EFS_TXN_EXCL_VALUE` | 0 | 0.0055 | `raft_host.c:host_prep_value 24320` | Conditional exclusive intent with an exact prior value and replacement or deletion. |
| `EFS_MD_CMD_DECIDE` | 0 | 0.0005 | `raft_host.c:host_resize_decide 24539–24545, pack_decide 8914` | Record the coordinator decision and participant list. |
| `EFS_MD_CMD_SESSION/EFS_MD_SESS_REGISTER` | 0 | 0.0155 | `inode_rpc.c:efs_client_rpc_publication_session 3156–3167` | Register a participant shard in the owner session. |
| `EFS_MD_CMD_SESSION/EFS_MD_SESS_REGISTER_ESTABLISH` | 0 | 0.0155 | `inode_rpc.c:efs_client_rpc_publication_session 3156–3167` | Register and establish a shard together. |
| `EFS_MD_CMD_GC_ACK` | 0 | 0.0150 | `raft_host.c:host_gc_ack_flush 13349` | Acknowledge completed garbage collection work. |
| `EFS_MD_CMD_CLOSE_STEP/EFS_CLOSE_STEP_LOCKS` | 0 | 0.0005 | `raft_host.c:host_gc_close_step_pass 12109–12110` | Advance lock cleanup for a pending close. |
| `EFS_MD_CMD_CLOSE_STEP/EFS_CLOSE_STEP_RETIRE` | 0 | 0.0010 | `raft_host.c:host_gc_close_retire_batch 24246–24260` | Retire an eligible close obligation. |
| `EFS_MD_CMD_PUT_TICKET_ADMIT` | 0 | 0.4960 | `inode_rpc.c:rpc_put_ticket 3499` | Record the PUT ticket and pending placement intent. |
| `EFS_MD_CMD_REPORT_PUBLISH` | 0 | 0.4960 | `raft_host.c:host_pub_batch_propose 32167` | Publish the ticketed chunk mapping and lane update. |
| `EFS_MD_CMD_PUT_TICKET_SETTLE` | 0 | 0.4960 | `inode_rpc.c:rpc_put_ticket 3500` | Settle the ticket and retire its stream head when eligible. |
| `EFS_MD_CMD_BOOTSTRAP_LANE` | 0 | 0.0155 | `raft_host.c:host_bootstrap_lane 8831` | Initialize a lane’s authority and state. |
| `EFS_MD_CMD_TXN_RETIRE` | 0 | 0.0005 | `raft_host.c:host_txn_retire 12231` | Retire a transaction after participants resolved it. |
| `EFS_MD_CMD_TXN_BATCH/EFS_MD_CMD_RESOLVE` | 0 | 0.0005 | `raft_host.c:host_txn_batch_add 23831–23849` | One group’s batch of participant resolutions. 2 embedded commands across this row. |
| `EFS_MD_CMD_SESSION/EFS_MD_SESS_ESTABLISH` | 2 | 0.0155 | `inode_rpc.c:efs_client_rpc_publication_session 3156–3167` | Establish the epoch on the participant shard. |
| `EFS_MD_CMD_ACTIVATE_LANE` | 2 | 0.0155 | `raft_host.c:host_pub_pack_inner 31628` | Set the inode’s active lane mask for publication. |
| `EFS_MD_CMD_GC_ACK` | 2 | 0.0150 | `raft_host.c:host_gc_ack_flush 13349` | Acknowledge completed garbage collection work. |
| `EFS_MD_CMD_PUT_TICKET_ADMIT` | 2 | 0.5040 | `inode_rpc.c:rpc_put_ticket 3499` | Record the PUT ticket and pending placement intent. |
| `EFS_MD_CMD_REPORT_PUBLISH` | 2 | 0.5040 | `raft_host.c:host_pub_batch_propose 32167` | Publish the ticketed chunk mapping and lane update. |
| `EFS_MD_CMD_PUT_TICKET_SETTLE` | 2 | 0.5040 | `inode_rpc.c:rpc_put_ticket 3500` | Settle the ticket and retire its stream head when eligible. |

### Unlink · unlink

| Command type | Group | Records per call | Proposed by (file:function, line) | What it stores |
| --- | --- | --- | --- | --- |
| `EFS_MD_CMD_REAP_MULTI` | 2 | 0.0025 | `raft_host.c:host_gc_reap_pass 13315–13334` | Complete a batch of eligible inode reaps. |
| `EFS_MD_CMD_UNLINK_GUARD` | 2 | 1.0000 | `raft_host.c:host_unlink_impl 28280` | Check the victim condition and apply the unlink together. |

### Mkdir · mkdir

| Command type | Group | Records per call | Proposed by (file:function, line) | What it stores |
| --- | --- | --- | --- | --- |
| `EFS_MD_CMD_SESSION/EFS_MD_SESS_REGISTER` | 0 | 0.0005 | `raft_host.c:host_namespace_session_prepare 22191–22211` | Register a participant shard in the owner session. |
| `EFS_MD_CMD_CREATE (flags 0x01)` | 2 | 0.9995 | `raft_host.c:server_raft_host_mkdir 26687–26697` | Directory inode and name, parent updates and operation receipt. |
| `EFS_MD_CMD_CREATE (flags 0x21)` | 2 | 0.0005 | `raft_host.c:server_raft_host_mkdir 26687–26697` | Directory inode and name, parent updates and operation receipt with first-use shard admission. |

### Exclusive open, held · open

| Command type | Group | Records per call | Proposed by (file:function, line) | What it stores |
| --- | --- | --- | --- | --- |
| `EFS_MD_CMD_CREATE (flags 0x03)` | 0 | 1.0000 | `raft_host.c:host_create_ex 22800` | New inode and name, parent change, operation receipt and pending ownership flag. |
| `EFS_MD_CMD_SESSION/EFS_MD_SESS_LEASE_EDGE_DEFERRED` | 0 | 1.0000 | `inode_rpc.c:efs_client_rpc_lease_edge 2936` | Lease or pending-owner transition, its receipt and any deferred close obligation. |
| `EFS_MD_CMD_SESSION/EFS_MD_SESS_REGISTER_ESTABLISH` | 0 | 0.0005 | `raft_host.c:host_namespace_session_prepare 22191–22211` | Register and establish a shard together. |
| `EFS_MD_CMD_SESSION/EFS_MD_SESS_DELEG_SYNC` | 0 | 0.9995 | `raft_host.c:host_delegation_sync 18625–18626` | Record on the home group that the mirror is synchronized. |
| `EFS_MD_CMD_SESSION/EFS_MD_SESS_DELEG_MIRROR` | 2 | 1.0000 | `raft_host.c:host_delegation_sync 18619–18621` | Mirror delegation state into the other group. |
| `EFS_MD_CMD_PACK_UNINDEX` | 2 | 0.0005 | `packer.c:pk_unindex 943` | Remove packer index candidates. |

### Close held descriptors · close

| Command type | Group | Records per call | Proposed by (file:function, line) | What it stores |
| --- | --- | --- | --- | --- |
| `EFS_MD_CMD_SESSION/EFS_MD_SESS_LEASE_EDGE_DEFERRED` | 0 | 0.9415 | `inode_rpc.c:efs_client_rpc_lease_edge 2936` | Lease or pending-owner transition, its receipt and any deferred close obligation. |
| `EFS_MD_CMD_SESSION/EFS_MD_SESS_COLLECT` | 0 | 0.0255 | `session_revoke.c:efs_session_collect_sweep 428` | Advance the acknowledgment floor and collect covered receipts. |
| `EFS_MD_CMD_SESSION/EFS_MD_SESS_DELEGATE` | 0 | 0.9975 | `inode_rpc.c:delegation_submit 5914` | Update inode delegation ownership and generation. |
| `EFS_MD_CMD_SESSION/EFS_MD_SESS_DELEG_SYNC` | 0 | 0.9850 | `raft_host.c:host_delegation_sync 18625–18626` | Record on the home group that the mirror is synchronized. |
| `EFS_MD_CMD_SESSION/EFS_MD_SESS_COLLECT` | 2 | 0.0240 | `session_revoke.c:efs_session_collect_sweep 428` | Advance the acknowledgment floor and collect covered receipts. |
| `EFS_MD_CMD_SESSION/EFS_MD_SESS_DELEG_MIRROR` | 2 | 0.9885 | `raft_host.c:host_delegation_sync 18619–18621` | Mirror delegation state into the other group. |

## Readout and scope

* The release management views give group roles and indexes (`src/mgmt/efs_mgmt.c:cmd_raft_status`, 1290 onward). `EFS_BATCH_OBS=1` counts a command byte without a group or subtype (`src/raft/raft_log.c:311–313`, `src/common/batch_obs.c:82–91`). I left it off and used read-only positional reads after each measured loop. No new product instrumentation was needed.
* One shared file, `n1/mdraft/log/raft.log`, holds both groups. `src/raft/raft_disk_internal.h:29–37` defines its eight-byte header and entry type 2. Starting at each record, zero-based offsets are length at +4 (add 8 for the next frame), record type at +8, group at +9, index at +13, command length at +29 and **command tag at +33**. The integers are big-endian. See `src/raft/raft_log.c:48–52,57–87,118–120` and `include/efs/meta_cmd.h:6–12`. Preallocated space past the selected indexes is ignored.
* Subtype or CREATE flags are at +34 where applicable. A TXN_BATCH has its nested command tag there and a two-byte count at +35 (`include/efs/meta_cmd.h:152–158`). It costs one replicated record. PREPARE kind comes from `src/server/raft_host.c:8888–8889` and `include/efs/txn.h:42–78`. The CLOSE_STEP phase is the single byte at command offset 45, record offset 78 (`include/efs/meta_cmd.h:107`, `include/efs/session.h:201–202`). No command body was copied. CREATE flags 0x01, 0x02 and 0x20 denote operation identity, pending ownership and mkdir admission (`src/server/raft_host.c:945–952`).
* Each count uses the selected member’s applied indexes in **(start, end]** for groups 0 and 2. Both indexes were read before releasing the writer and after it returned, with `efs-mgmt raft-status` on all three members. All 16 group deltas reconcile to contiguous, distinct entry indexes. Empty group deltas count as zero. The reader checks structure and lengths and relies on the release’s own log integrity checks. It does not read payloads to recompute checksums.
* In one mount, each workload used its own directory descriptor. Empty creates used exclusive open and close. Rename and unlink used previously prepared source files, with absent rename targets. The writes used one private open file per workload. The split test raised only the client driver’s descriptor soft limit from 1,024 to 4,096 under its existing hard limit, kept 2,000 exclusive opens live, then closed each descriptor. Listing and length checks were outside the windows. Close can return before deferred work is applied. These are observed interval counts, without a trailing drain or subtraction of background records.

## Reproduce

Use the checkout, binary verification and fresh dated names in [paths.md](paths.md), then run `python3 -Bu nextd/series.py commands`. This stages the drivers, starts both screens, checks that the runs ended and collects results. The actual staged input is retained locally in `nextd/commands/stage-{server,client}` with the launch commands in `go-{server,client}`.

Server run `fcstor012:/data1/08/astra-commands-20261229d/` contains `member.jsonl`, `<label>.entries.csv` for each command window and `<label>-{start,end}-{1,2,3}.raft`. Client run `fstor007:/data1/efs/runs/astra-commands-20261229d/` contains `results.jsonl`, `run.out` and mount logs.
