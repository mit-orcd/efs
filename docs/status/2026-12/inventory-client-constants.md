# Client limits and time constants

Inventory at `f86db27ba` for `src/client` and `include/efs`.
Rows are ordered by time, count, then size. Values expressed as formulas use
the names from the source. Use counts are identifier occurrences in source
and header files under `src/` and `include/`, excluding macro definitions,
comments and string literals. A reference in another macro's value counts
as a use. Runtime inputs are listed where they replace the constant at a
use site.

| Name | Value | File and line | What it bounds | Environment or mount override | Uses |
| --- | --- | --- | --- | --- | ---: |
| `ADMIT_WAIT_MS` | 1,000 ms | `src/client/put_ticket_owner.c:27` | ticket admission wait | None | 1 |
| `COLLECT_QUIET_MS` | 100 ms | `src/client/inode_rpc.c:5685` | session collector pacing | None | 2 |
| `COLLECT_RETRY_MAX_MS` | 60,000 ms | `src/client/inode_rpc.c:5684` | maximum session collection retry delay | None | 2 |
| `COLLECT_RETRY_MIN_MS` | 5,000 ms | `src/client/inode_rpc.c:5683` | initial session collection retry delay | None | 2 |
| `EFS_APPEND_ABANDON_MS` | 10,000 ms | `src/client/efs_fuse/append.c:621` | append abandonment wait | None | 2 |
| `EFS_APPEND_HOLDER_MS` | 1,000 ms | `src/client/efs_fuse/append.c:623` | append holder check pacing | None | 1 |
| `EFS_APPEND_OWED_SAY_MS` | 30,000 ms | `src/client/efs_fuse/append.c:633` | append owed diagnostic cadence | None | 1 |
| `EFS_BOOT_BOUND_MS` | 35,000 ms | `src/client/efs_fuse/main.c:633` | FUSE bootstrap deadline | None | 2 |
| `EFS_BOOT_DECLARE_MS` | 3,000 ms | `src/client/efs_fuse/main.c:648` | protocol declaration per node during bootstrap | None | 3 |
| `EFS_BUSY_PACE_MS(attempt)` | `(50 << ((attempt) < 4 ? (attempt) : 4))` ms | `include/efs/busy_pace.h:6` | retry delay for BUSY responses, capped at attempt four | None | 4 |
| `EFS_CLIENT_CONN_IDLE_MS` | 30,000 ms | `src/client/node_cache.c:151` | idle connection retention | None | 1 |
| `EFS_CONNECT_TIMEOUT_SEC` | 2 s | `include/efs/network.h:16` | connection setup and resolution deadline | None | 5 |
| `EFS_FLUSH_ROUNDS_MS` | 8,000 ms | `src/client/write.c:10592` | time after round one to start another flush round without a wait scope | None | 2 |
| `EFS_HEARTBEAT_MS` | 2,000 ms | `include/efs/common.h:76` | heartbeat interval | None | 3 |
| `EFS_IO_TIMEOUT_MS` | 30,000 ms | `include/efs/common.h:77` | default I/O timeout | `EFS_FAULT_FULL_WAIT_MS` via `EFS_WAIT_B_MS` for full-member wait in fault builds | 127 |
| `EFS_NODE_ADMISSION_MS` | 5,000 ms | `src/client/node_cache.c:41` | node connection admission wait | None | 2 |
| `EFS_NODE_DOWN_MS` | 30,000 ms | `src/client/node_cache.c:31` | down-marked peer cooldown | None | 4 |
| `EFS_NODE_PROBE_MS` | 1,000 ms | `src/client/node_cache.c:38` | silence before a real peer exchange | None | 4 |
| `EFS_PACK_EPOCH_S` | 60 s | `include/efs/pack_mapping.h:173` | packing candidate epoch duration | None | 3 |
| `EFS_PENDING_CREATE_BOUND_MS` | 30,000 ms | `src/client/efs_fuse/open.c:972` | pending-create drain attempt and unmount drain | None | 2 |
| `EFS_PUT_ADMIT_LINGER_US` | 1,000 µs | `src/client/client_internal.h:536` | PUT admission batch linger | None | 2 |
| `EFS_RAFT_SILENT_TICKS` | 400 ticks | `include/efs/protocol.h:787` | Raft member silence threshold | None | 5 |
| `EFS_RECEIPT_TURN_MS` | 2,000 ms | `src/client/inode_rpc.c:4793` | receipt polling turn | None | 2 |
| `EFS_RPC_ANSWER_MS` | 1,000 ms | `src/client/client_internal.h:685` | time reserved for an RPC answer | None | 3 |
| `EFS_SESSION_CLEANUP_BUDGET_MS` | 20,000 ms | `include/efs/session_revoke.h:84` | session cleanup wait budget | None | 1 |
| `EFS_STOP_MS` | 60,000 ms | `src/client/stop_control.h:23` | stop watchdog deadline | None | 3 |
| `EFS_TXN_DECISION_RETAIN_NS` | `(60 * 1000000000)` ns | `include/efs/txn.h:356` | retired transaction decision retention | None | 4 |
| `EFS_VIEW_AWAIT_MS` | 2,000 ms | `src/client/node_cache.c:205` | membership refresh wait | None | 1 |
| `EFS_VIEW_MISS_MS` | 1,000 ms | `src/client/node_cache.c:206` | membership refresh pacing after a miss | None | 1 |
| `EFS_VIEW_POLL_MS` | 1,000 ms | `src/client/node_cache.c:202` | membership poll interval | None | 1 |
| `EFS_VIEW_REFUSE_LOG_MS` | 30,000 ms | `src/client/node_cache.c:207` | membership refusal log cadence | None | 1 |
| `EFS_WAIT_B_MS` | `EFS_IO_TIMEOUT_MS` ms | `src/client/progress.h:130` | default progress wait budget | `EFS_FAULT_FULL_WAIT_MS` for full-member wait in fault builds | 21 |
| `FEATURES_TTL_MS` | 2,000 ms | `src/client/efs_fuse/support.c:233` | FUSE features cache lifetime | None | 1 |
| `K159_AGE_US` | `((uint64_t)EFS_IO_TIMEOUT_MS * 1000)` µs | `src/client/efs_fuse/lookup.c:51` | age allowed for lookup proof | None | 2 |
| `LL_DATA_DEADLINE_MS` | 16,000 ms | `src/client/efs_fuse/ll_run.c:295` | low-level FUSE data request deadline | None | 1 |
| `PUT_AWAY_MARK_MS` | 10,000 ms | `src/client/write.c:5949` | retention of a PUT-away mark | None | 1 |
| `PUT_FULL_ASK_MS` | 50 ms | `src/client/put_full.h:53` | full-PUT admission ask pacing | None | 3 |
| `PUT_FULL_MARK_MS` | 10,000 ms | `src/client/write.c:5921` | retention of a full-PUT mark | None | 1 |
| `PUT_SPARE_PROBE_MS` | 250 ms | `src/client/write.c:5983` | spare PUT probe pacing | None | 3 |
| `QLOCK_REPORT_MS` | 1,000 ms | `src/client/progress.c:12` | queued-lock wait reporting threshold | None | 2 |
| `RECLAIM_EMPTY_NAP_NS` | `(10 * 1000 * 1000)` ns | `src/client/write.c:13077` | reclaim worker nap on an empty pass | None | 1 |
| `SETTLE_PERIOD_MS` | 250 ms | `src/client/put_ticket_owner.c:29` | background ticket settlement cadence | None | 3 |
| `WAKE_BUDGET_MS` | 20 ms | `src/client/stage_evict.c:460` | staging eviction work per wake | None | 2 |
| `ADMIT_GROUPS` | 4 groups | `src/client/put_ticket_owner.c:394` | Raft groups tracked for admission | None | 7 |
| `APPEND_MU_N` | 64 locks | `src/client/efs_fuse/append.c:25` | append mutex stripes | None | 4 |
| `BUFPOOL_MAX_FREE` | `(BUF_SLAB_N * BUF_SLAB_MAX)` buffers | `src/client/bufpool.c:18` | free buffer retention ceiling | None | 1 |
| `BUF_SLAB_MAX` | 64 slabs | `src/client/bufpool.c:17` | pool slab capacity | None | 3 |
| `BUF_SLAB_N` | 256 buffers | `src/client/bufpool.c:16` | buffers per pool slab | None | 3 |
| `CBASE_SLOTS` | 4,096 slots | `src/client/write.c:895` | chunk-base cache | None | 2 |
| `CLOSE_ADMIT_SPINS` | 250 iterations | `src/client/efs_fuse/release.h:36` | close admission spins | None | 1 |
| `COMMIT_NODES` | 64 nodes | `src/client/data_commit.c:56` | nodes tracked for data COMMIT | None | 13 |
| `COMPACT_EVERY` | 4,096 evictions | `src/client/stage_evict.c:463` | staging index compaction cadence | None | 1 |
| `DCACHE_RECLAIM_THREADS` | 16 threads | `src/client/write.c:13013` | dirty cache reclaim workers | None | 1 |
| `DCACHE_SHARDS` | 64 shards | `src/client/write.c:6628` | dirty cache sharding | None | 38 |
| `DCACHE_SLOTS` | 65,536 slots | `src/client/write.c:6627` | dirty cache entries | None | 16 |
| `DELEG_BUCKETS` | 257 buckets | `src/client/efs_fuse/delegation.c:42` | delegation cache index | None | 15 |
| `DGOBJ_CAP` | `(1 << 21)` slots | `src/client/write.c:5183` | degraded-object table capacity | None | 1 |
| `DGOBJ_MIN` | 1,024 slots | `src/client/write.c:5182` | minimum degraded-object table allocation | None | 1 |
| `DGR_NAMES` | 6 names | `src/client/degraded_reason.c:7` | degraded reason labels | None | 3 |
| `EFS_APPEND_HOLDERS_MAX` | 8 holders | `include/efs/opid.h:106` | append holders per reservation record | None | 6 |
| `EFS_BOUNCE_POOL` | 256 buffers | `src/client/efs_fuse/writeback.c:101` | FUSE writeback bounce buffer pool | None | 3 |
| `EFS_CHUNK_DELTA_MAX` | 8 deltas | `include/efs/metadata.h:26` | delta fragments in a chunk mapping | None | 56 |
| `EFS_CHUNK_GROUP_SIZE` | `(1 << EFS_CHUNK_GROUP_SHIFT)` chunks | `include/efs/common.h:38` | chunk group size | None | 16 |
| `EFS_CLIENT_CONNS_PER_NODE` | 256 connections | `include/efs/common.h:60` | client connections in each node pool | None | 10 |
| `EFS_CLIENT_REVOKE_PARALLEL` | 16 workers | `src/client/inode_rpc.c:5849` | client session revocation fan-out | None | 1 |
| `EFS_DATA_COMMIT_HISTORY_MAX` | `(EFS_MAX_STORAGE_PATHS * EFS_DATA_COMMIT_RING)` samples | `include/efs/protocol.h:1030` | commit history entries across storage paths | None | 2 |
| `EFS_DATA_COMMIT_RING` | 7 samples | `include/efs/protocol.h:1029` | commit history entries per storage path | None | 5 |
| `EFS_DATA_PROVE_MAX` | 32 tickets | `include/efs/protocol.h:1056` | tickets in a data proof request | None | 14 |
| `EFS_DIRTY_RANGE_MAX` | 32 ranges | `include/efs/dirty_ranges.h:11` | ranges in a dirty range set | None | 4 |
| `EFS_DIR_LOCKS` | 64 locks | `src/client/client_internal.h:145` | directory lock stripes | None | 9 |
| `EFS_DIR_SPREAD_MIN` | `(1 << 16)` dirents | `include/efs/common.h:41` | directory entry threshold for spreading a directory | None | 2 |
| `EFS_EVICT_TABS_MAX` | 256 tables | `include/efs/metadata.h:444` | tables collected for inode-page eviction | None | 2 |
| `EFS_EXPIRY_PAGE_MAX` | 64 entries | `include/efs/expiry.h:12` | expiry records per page | None | 2 |
| `EFS_FENCE_HISTORY_MAX` | 32 entries | `include/efs/fence_view.h:11` | records per content fence history | None | 11 |
| `EFS_FENCE_PART_MAX` | 9 parts | `include/efs/fence_view.h:12` | base and publication-ordered spans per fence view | None | 8 |
| `EFS_FIND_RES_N` | 16 entries | `src/client/efs_fuse/find_res.c:9` | find result table | None | 6 |
| `EFS_FORMATION_MIN` | 3 nodes | `include/efs/membership.h:30` | members needed for cluster formation | None | 13 |
| `EFS_GC_FRAG_BATCH_MAX` | 1,024 fragments | `include/efs/protocol.h:565` | fragments per GC work batch | None | 1 |
| `EFS_GC_INODE_BATCH_MAX` | 1,024 inodes | `include/efs/protocol.h:593` | inodes per GC work batch | None | 1 |
| `EFS_GC_IO_CLASSES` | 3 classes | `include/efs/protocol.h:610` | garbage collection I/O accounting classes | None | 4 |
| `EFS_GC_SEGMENT_BATCH_MAX` | 256 segments | `include/efs/protocol.h:564` | segments per GC work batch | None | 7 |
| `EFS_GETCHUNKS_MAX` | 64 chunks | `include/efs/protocol.h:2030` | chunks requested in one GETCHUNKS RPC | None | 22 |
| `EFS_INO_PATH_SEGS` | 5 segments | `include/efs/common.h:110` | base-10,000 segments in an on-disk inode path | None | 8 |
| `EFS_INO_SLAB_ROWS` | `(EFS_META_PAGE_SIZE / EFS_INODE_ROW_SIZE)` rows | `include/efs/metadata.h:313` | rows per inode slab | None | 19 |
| `EFS_IO_STATS_CLASSES` | 5 classes | `include/efs/protocol.h:1166` | I/O classes in the stats reply | None | 9 |
| `EFS_KV_APPLY_KEYS` | 32,768 keys | `include/efs/kv.h:21` | keys in a single KV apply | None | 6 |
| `EFS_KV_DIGEST_KEYS` | 48 keys | `include/efs/protocol.h:326` | keys included in a KV digest detail reply | None | 3 |
| `EFS_KV_DIGEST_KINDS` | 64 kinds | `include/efs/protocol.h:325` | key kinds in a KV digest reply | None | 2 |
| `EFS_LISTEN_BACKLOG` | 512 connections | `include/efs/common.h:74` | pending connections on a listener | None | 2 |
| `EFS_LOCK_CAP` | 32 locks | `include/efs/lock.h:19` | lock records per inode | None | 8 |
| `EFS_LOCK_EXC_MAX` | 16 locks | `include/efs/lock.h:21` | exclusive lock records per inode | None | 13 |
| `EFS_LOOKUP_PATH_MAX_DEPTH` | 64 components | `include/efs/protocol.h:1331` | components in an inode path lookup | None | 3 |
| `EFS_MAX_EXPORTS` | 16 exports | `include/efs/common.h:64` | exports tracked in metadata | None | 4 |
| `EFS_MAX_NODES` | 16 nodes | `include/efs/common.h:55` | nodes in the cluster membership | None | 271 |
| `EFS_MAX_QUERY_USERS` | 256 users | `include/efs/protocol.h:1208` | users in the query policy | None | 1 |
| `EFS_MAX_STORAGE_PATHS` | 24 paths | `include/efs/common.h:69` | storage paths per node | None | 64 |
| `EFS_MD_TRUNC_SWEEP_LANES_MAX` | 16 lanes | `include/efs/meta_cmd.h:328` | lanes swept by one truncate apply entry | None | 2 |
| `EFS_MD_TXN_BATCH_MAX` | 96 commands | `include/efs/meta_cmd.h:231` | transaction commands per Raft entry | None | 7 |
| `EFS_META_APPEND_CATCHUP_MAX` | 32,766 reservations | `include/efs/meta_apply.h:174` | open reservations per append catch-up entry | None | 5 |
| `EFS_META_APPEND_COMPLETE_MAX` | 8 reservations | `include/efs/meta_apply.h:170` | offsets per append completion transaction | None | 4 |
| `EFS_META_FLUSH_PARALLEL` | 32 shards | `include/efs/common.h:96` | shard tables flushed concurrently | None | 0 |
| `EFS_META_FLUSH_POOL` | 4 workers | `src/client/client_internal.h:148` | metadata flush worker pool | None | 2 |
| `EFS_META_FLUSH_QLEN` | 64 jobs | `src/client/client_internal.h:149` | metadata flush queue | None | 5 |
| `EFS_META_GC_ACK_MAX` | 128 acks | `include/efs/meta_apply.h:1542` | fragment acknowledgements per GC apply | None | 9 |
| `EFS_META_LANES` | 64 lanes | `include/efs/meta_apply.h:23` | publication lanes per inode | None | 219 |
| `EFS_META_MAX_SHARDS` | 4,096 shards | `include/efs/common.h:92` | shards in a metadata table | None | 2 |
| `EFS_META_PATH_MAX` | 64 components | `include/efs/meta_apply.h:667` | components in a metadata path request | None | 6 |
| `EFS_META_PUBLICATION_MAX_RECEIPTS` | 64 receipts | `include/efs/meta_apply.h:1145` | publication acknowledgement entries | None | 13 |
| `EFS_META_READ_ROUTES` | 128 routes | `src/client/metadata_read_route.h:10` | metadata read route cache | None | 3 |
| `EFS_META_REAP_BATCH_MAX` | 8 records | `include/efs/meta_apply.h:1521` | keys per inode reap batch | None | 9 |
| `EFS_META_STAT_TRIES` | 4 attempts | `include/efs/meta_apply.h:1018` | metadata stat attempts | None | 1 |
| `EFS_META_SWEEP_BATCH_MAX` | 8 records | `include/efs/meta_apply.h:1511` | chunk indices per lane sweep batch | None | 10 |
| `EFS_METRIC_BATCH` | 64 samples | `include/efs/metrics.h:14` | pending metric updates before flush | None | 1 |
| `EFS_METRIC_THREADS` | 64 threads | `include/efs/metrics.h:13` | per-thread metric slots | None | 3 |
| `EFS_NODE_DOWN_FAILS` | 4 failures | `src/client/node_cache.c:25` | consecutive failures before marking a node down | None | 3 |
| `EFS_NUM_FRAGMENTS` | 3 fragments | `include/efs/common.h:47` | erasure-coded fragments in a stripe | None | 471 |
| `EFS_OPID_INFLIGHT` | `EFS_OPID_REPLY_CACHE` operations | `src/client/client_internal.h:165` | outstanding operation IDs per window | None | 18 |
| `EFS_OPID_REPLY_CACHE` | 16 entries | `include/efs/opid.h:20` | cached operation replies per window | None | 17 |
| `EFS_PACK_INDEX_MAX` | 512 entries | `include/efs/pack_mapping.h:234` | candidate keys in one pack index batch | None | 5 |
| `EFS_PACK_MAPPING_OBJECT_MAX` | 64 objects | `include/efs/pack_mapping.h:24` | objects tracked in a pack mapping update | None | 4 |
| `EFS_PACK_MAX_RECORDS` | 512 records | `include/efs/packed_segment.h:16` | records per packed segment | None | 23 |
| `EFS_PACK_RETIRE_MAX` | 256 segments | `include/efs/pack_mapping.h:121` | segments in one pack retirement | None | 4 |
| `EFS_PACK_SWITCH_MAX` | 128 members | `include/efs/pack_mapping.h:98` | members in one pack switch | None | 10 |
| `EFS_PACK_UNINDEX_MAX` | 512 entries | `include/efs/pack_mapping.h:194` | candidate keys removed in one batch | None | 5 |
| `EFS_PENDING_CREATES_MAX` | 128 creates | `src/client/efs_fuse/open.c:971` | pending create table capacity | None | 4 |
| `EFS_PUB_STAGE_RESOLVE_MAX` | 64 records | `include/efs/meta_apply.h:1188` | stage records resolved on one shard per RESOLVE | None | 4 |
| `EFS_PUB_UNIT_MAX` | 64 records | `include/efs/protocol.h:1785` | adjacent records for one inode in a publication unit | None | 13 |
| `EFS_PUT_ORPHAN_BATCH_MAX` | 32 items | `include/efs/put_orphan.h:27` | records per pass, items per member call and tickets per ACK | None | 20 |
| `EFS_PUT_ORPHAN_DELETE_MAX` | 32 items | `include/efs/protocol.h:395` | items per orphan delete request | None | 7 |
| `EFS_PUT_TICKET_BATCH_MAX` | 32 tickets | `include/efs/put_ticket.h:18` | tickets in one batched admission or settle command | None | 25 |
| `EFS_PUT_TICKET_DRAIN_MAX` | 64 tickets | `include/efs/put_ticket.h:112` | tickets retired by one DRAIN apply | None | 2 |
| `EFS_PUT_TICKET_MAX` | 4,096 tickets | `include/efs/put_ticket.h:16` | live tickets per session and lane-shard stream | None | 3 |
| `EFS_PUT_TICKET_SETTLE_MAX` | 32 tickets | `include/efs/put_ticket.h:17` | tickets in one SETTLE command | None | 10 |
| `EFS_QUERY_GROUPS` | 128 groups | `include/efs/protocol.h:1231` | supplementary groups in a query request | None | 6 |
| `EFS_QUERY_MAX_VISITS` | 1,000,000 visits | `include/efs/protocol.h:1233` | entries visited by a query | None | 2 |
| `EFS_RAFT_AE_MAX` | 128 entries | `include/efs/raft.h:107` | entries per AppendEntries request | None | 11 |
| `EFS_RAFT_HOST_MAX_GROUPS` | 4 groups | `include/efs/protocol.h:781` | Raft groups hosted on one node | None | 23 |
| `EFS_RAFT_MAX_PEERS` | `EFS_MAX_NODES` peers | `include/efs/raft.h:25` | peers in a Raft group | None | 89 |
| `EFS_RAFT_RECV_MAX` | 16 messages | `include/efs/raft.h:279` | slots in the Raft snapshot receive table | None | 7 |
| `EFS_RAFT_STATUS_PEERS` | `EFS_MAX_NODES` peers | `include/efs/protocol.h:785` | peers in a Raft status reply | None | 8 |
| `EFS_READDIR_MAX` | 256 dirents | `include/efs/protocol.h:1506` | entries returned per directory page | None | 15 |
| `EFS_READDIR_SCAN_MAX` | 32,768 dirents | `include/efs/protocol.h:1508` | entries scanned per directory page | None | 1 |
| `EFS_READ_PREFETCH_DEPTH` | 16 chunks | `src/client/read.c:2282` | read prefetch window | None | 5 |
| `EFS_RECOVERY_SCAN_PAGE` | 128 items | `include/efs/protocol.h:370` | records per recovery scan page | None | 4 |
| `EFS_RECOVERY_SHARD_END` | 4,096 shards | `include/efs/protocol.h:372` | exclusive shard bound for recovery scans | None | 8 |
| `EFS_REPORT_REPAIR_MAX` | 8 inodes | `src/client/write.c:1629` | repair or missing inode list per report | None | 4 |
| `EFS_RMSG_QUEUE_MAX` | 4 messages | `include/efs/rdma_message.h:13` | RDMA messages queued per connection | None | 4 |
| `EFS_SEGMENT_AUDIT_MAX` | 256 segments | `include/efs/protocol.h:556` | items per segment audit request | None | 7 |
| `EFS_SESSION_CLEANUP_MAX` | 8 items | `include/efs/session.h:25` | keys selected per session cleanup batch | None | 15 |
| `EFS_SESSION_REVOKE_PARALLEL_MAX` | 32 workers | `include/efs/session_revoke.h:18` | parallel session revocation workers | None | 3 |
| `EFS_SIM_MAX_CLIENTS` | 4 clients | `include/efs/sim.h:21` | clients in the simulator | None | 4 |
| `EFS_SIM_MAX_SERVERS` | 8 servers | `include/efs/sim.h:20` | servers in the simulator | None | 13 |
| `EFS_SIM_RAFT_N` | 3 replicas | `include/efs/sim.h:23` | replicas per simulated Raft group | None | 15 |
| `EFS_STOP_PARK` | 4 sockets | `src/client/stop_control.h:26` | stop watchdog parked sockets | None | 3 |
| `EFS_SYNC_STATS_ROOTS` | 8 roots | `include/efs/protocol.h:1082` | roots in the sync stats reply | None | 3 |
| `EFS_TXN_APPLY_RECORDS` | `(EFS_KV_APPLY_KEYS / EFS_TXN_RECORD_APPLY_KEYS)` records | `include/efs/txn.h:31` | records within a KV apply key budget | None | 2 |
| `EFS_TXN_DROP_ITEMS` | 32 items | `include/efs/txn.h:25` | items per DROP batch | None | 4 |
| `EFS_TXN_MAX_PART` | 144 participants | `include/efs/txn.h:24` | participants per transaction | None | 42 |
| `EFS_TXN_MAX_PENDING` | 16 transactions | `include/efs/txn.h:470` | pending transactions tracked for one key | None | 3 |
| `EFS_TXN_NAMESPACE_MAX_PART` | `EFS_TXN_MAX_PART` participants | `include/efs/txn.h:32` | participants in a namespace transaction | None | 17 |
| `EFS_TXN_RECORD_APPLY_KEYS` | 4 keys | `include/efs/txn.h:30` | keys charged for one transaction record | None | 2 |
| `EFS_TXN_RED_COLLECT_MAX` | `(1 << 20)` records | `include/efs/txn.h:139` | reduction records collected in one scan | None | 2 |
| `EFS_TXN_RESOLVE_BLOCK` | 48 items | `include/efs/txn.h:29` | items added at each RESOLVE batch growth | None | 10 |
| `EFS_TXN_RETIRE_SCAN` | 32 decisions | `include/efs/txn.h:357` | decision records scanned in one retirement pass | None | 5 |
| `EFS_VQ_N` | 64 entries | `src/client/efs_fuse/support.c:532` | virtual query cache | None | 9 |
| `EFS_WALK_BATCH_MIN` | 8 components | `src/client/ops.c:1608` | minimum path walk batching threshold | None | 1 |
| `EFS_WALK_MAX_COMPS` | 2,048 components | `src/client/ops.c:1605` | path walk component budget | None | 2 |
| `EFS_WB_DEPTH` | 256 jobs | `src/client/efs_fuse/writeback.c:12` | FUSE writeback queue | None | 7 |
| `EFS_WB_INO_STRIPES` | 64 stripes | `src/client/efs_fuse/writeback.c:75` | FUSE writeback inode locking | None | 3 |
| `EFS_WB_RESERVED` | 4 workers | `src/client/efs_fuse/writeback.c:16` | FUSE writeback reserved workers | None | 1 |
| `EFS_WB_WORKERS_MAX` | 16 workers | `src/client/efs_fuse/writeback.c:14` | FUSE writeback worker ceiling | None | 10 |
| `EFS_WRITE_PIPELINE` | 64 writes | `include/efs/common.h:63` | chunks in the write pipeline | None | 30 |
| `EPOCH_BUCKETS` | 65,536 buckets | `src/client/ops.c:352` | inode epoch index | None | 2 |
| `EPOCH_SLOTS` | 4,096 slots | `src/client/ops.c:343` | minimum inode epoch table allocation | None | 3 |
| `EPOCH_SWEEP_MIN` | 4,096 entries | `src/client/ops.c:353` | inode epoch sweep threshold | None | 3 |
| `EVICT_BATCH` | 64 entries | `src/client/stage_evict.c:458` | staged entries evicted in one batch | None | 1 |
| `FILE_STORED_N` | 1,024 slots | `src/client/progress.c:511` | stored file progress records | None | 3 |
| `FLUSH_REFILL` | `(EFS_WRITE_PIPELINE / 2)` chunks | `src/client/write.c:9778` | flush pipeline refill threshold | None | 1 |
| `GEN_SLOTS` | 4,096 slots | `src/client/put_ticket_owner.c:98` | generation table allocation | None | 3 |
| `GET_POOL_N` | 64 workers | `src/client/read.c:1910` | GET worker pool | None | 5 |
| `GET_POOL_QDEPTH` | 32 jobs | `src/client/read.c:1906` | GET worker queue depth | None | 7 |
| `IDIRTY_BUCKETS` | 4,096 buckets | `src/client/write.c:1056` | dirty inode index | None | 9 |
| `K159_ARM` | 16 slots | `src/client/efs_fuse/lookup.c:48` | lookup proof arming table | None | 12 |
| `K159_PINS` | 16 pins | `src/client/efs_fuse/lookup.c:49` | lookup proof pin table | None | 15 |
| `K159_TRIES` | 6 attempts | `src/client/efs_fuse/lookup.c:50` | lookup proof attempts | None | 1 |
| `LEDGER_MAX` | 65,536 tickets | `src/client/put_ticket_owner.c:20` | live tickets in the mount ledger | None | 5 |
| `LEDGER_SLOTS` | `(LEDGER_MAX + LEDGER_MAX / 4 + 1)` slots | `src/client/put_ticket_owner.c:23` | mount ticket ledger allocation | None | 3 |
| `LL_INVAL_Q` | 256 entries | `src/client/efs_fuse/support.c:363` | low-level invalidation queue | None | 4 |
| `LL_READ_REFS_MAX` | 32 references | `src/client/efs_fuse/ll_run.c:311` | low-level read buffer references | None | 3 |
| `MAP_FRESH_SLOTS` | 65,536 slots | `src/client/ops.c:694` | mapping freshness cache | None | 2 |
| `MAP_FRESH_STRIPES` | 64 stripes | `src/client/ops.c:695` | mapping freshness lock striping | None | 4 |
| `MAP_OPEN_SLOTS` | 4,096 slots | `src/client/ops.c:700` | open mapping cache | None | 2 |
| `MAP_SNAPSHOT_TRIES` | 4 attempts | `src/client/ops.c:924` | mapping snapshot attempts | None | 1 |
| `MTIME_PIN_MAX` | 256 inodes | `src/client/write.c:1822` | pending mtime pins | None | 3 |
| `OBJECT_BITS` | 17 bits | `src/client/put_ticket_owner.c:24` | object index bucket addressing | None | 2 |
| `OPEN_DRAIN_PER_PASS` | 4,096 items | `src/client/efs_fuse/open.c:74` | open release obligations per drain pass | None | 1 |
| `OPEN_EDGE_SHARDS` | 64 shards | `src/client/efs_fuse/open.c:134` | open edge table sharding | None | 3 |
| `OPEN_REF_BUCKETS` | 4,096 buckets | `src/client/efs_fuse/open.c:73` | open reference index | None | 2 |
| `PASS_STREAMS` | 1,024 streams | `src/client/put_ticket_owner.c:746` | ticket streams visited per settlement pass | None | 3 |
| `PLOCK_OWED_PASS` | 16 items | `src/client/efs_fuse/plock_init.c:618` | POSIX lock debts serviced per pass | None | 2 |
| `PP_METRICS` | 20 metrics | `src/client/put_phase_layout.h:7` | PUT phase diagnostic metrics | None | 7 |
| `PP_PHASES` | 6 phases | `src/client/put_phase_layout.h:8` | PUT phase diagnostic phases | None | 4 |
| `PP_SLOTS` | 256 slots | `src/client/put_phase_layout.h:4` | PUT phase diagnostic slots | None | 5 |
| `PUB_SLOTS` | 64 slots | `src/client/write.c:1146` | publication ownership table | None | 21 |
| `PULL_FAN` | 16 requests | `src/client/ops.c:994` | parallel metadata pulls | None | 4 |
| `PUTID_MIN` | 65,536 slots | `src/client/write.c:577` | minimum PUT identity table allocation | None | 1 |
| `PUT_POOL_QDEPTH` | 32 jobs | `src/client/write.c:13403` | PUT worker queue depth | None | 4 |
| `RDCACHE_SLOTS` | 4,096 slots | `src/client/read.c:1056` | read cache capacity | None | 7 |
| `RDCACHE_STEAL_WINDOW` | 64 slots | `src/client/read.c:1187` | read cache steal search | None | 2 |
| `RDCACHE_STRIPES` | 64 stripes | `src/client/read.c:1058` | read cache lock striping | None | 14 |
| `RDCACHE_WAYS` | 2 ways | `src/client/read.c:1057` | read cache associativity | None | 13 |
| `READ_KNOWN_SLOTS` | 64 slots | `src/client/read.c:2457` | known-chunk cache | None | 2 |
| `READ_SNAPSHOT_ROUNDS` | 4 rounds | `src/client/read.c:3255` | read snapshot attempts | None | 2 |
| `READ_TAG_SLOTS` | 4,096 slots | `src/client/read.c:2467` | read tag table | None | 4 |
| `RECALL_WORKERS` | 4 workers | `src/client/efs_fuse/delegation.c:68` | delegation recall pool | None | 3 |
| `REPLAY_THREADS` | 16 threads | `src/client/write.c:2245` | write replay workers | None | 2 |
| `REPORT_LANDED_CHUNKS` | 8,192 chunks | `src/client/write.c:1968` | landed chunk tracking for REPORT | None | 1 |
| `RW_FREE_ROUNDS` | 2 rounds | `src/client/rw_span.c:7` | wait-free read/write rounds | None | 1 |
| `SCAN_BATCH` | 256 entries | `src/client/stage_evict.c:459` | staging index entries scanned in one batch | None | 2 |
| `SEEK_LAYOUT_WINDOWS` | 32 windows | `src/client/efs_fuse/release.c:174` | layout windows per seek | None | 1 |
| `SEEK_VIEW_TRIES` | 4 attempts | `src/client/efs_fuse/release.c:175` | seek view attempts | None | 1 |
| `SHARED_CALLS` | 64 slots | `src/client/write.c:1184` | shared publication call slots | None | 3 |
| `SIZE_OWED_BUCKETS` | 256 buckets | `src/client/write.c:2751` | owed-size index | None | 2 |
| `STRIPE_BUCKETS` | `(1 << 16)` buckets | `src/client/data_commit.c:52` | fragment stripe record index | None | 5 |
| `STRIPE_CAP` | `(1 << 18)` records | `src/client/data_commit.c:54` | fragment stripe records before a sweep | None | 4 |
| `TAB_EVICT` | 64 rows | `src/client/stage_evict.c:592` | metadata table rows evicted in one batch | None | 1 |
| `TAB_SCAN` | 256 rows | `src/client/stage_evict.c:591` | metadata table rows examined in one batch | None | 2 |
| `UNIT_BUCKETS` | 256 buckets | `src/client/write.c:11016` | publication unit index | None | 1 |
| `VIC_SLOTS` | 1,024 slots | `src/client/inode_rpc.c:1715` | versioned inode cache | None | 2 |
| `WB_ERROR_BUCKETS` | 256 buckets | `src/client/write.c:170` | writeback error table | None | 3 |
| `BUF_PARITY_RESERVE` | `((uint64_t)EFS_WRITE_PIPELINE * EFS_CHUNK_SIZE)` bytes | `src/client/bufpool.c:71` | parity buffer reserve | None | 2 |
| `DCACHE_OWN_BYTES` | `(EFS_CHUNK_SIZE / 8)` bytes | `src/client/write.c:6632` | dirty cache ownership bitmap | None | 9 |
| `DCACHE_OWN_WORDS` | `(DCACHE_OWN_BYTES / 8)` words | `src/client/write.c:6633` | dirty cache ownership bitmap | None | 3 |
| `EFS_APPEND_ACK_LEN` | `(EFS_APPEND_OPID_LEN + 8)` bytes | `include/efs/protocol.h:1727` | append ack wire length | None | 9 |
| `EFS_APPEND_OPID_LEN` | `(EFS_SESS_WIRE_LEN + 8)` bytes | `include/efs/protocol.h:1726` | append opid wire length | None | 4 |
| `EFS_BOUNCE_LARGE` | `(1 << 20)` bytes | `src/client/efs_fuse/writeback.c:103` | large FUSE writeback bounce buffer | None | 2 |
| `EFS_BOUNCE_SMALL` | `(128 << 10)` bytes | `src/client/efs_fuse/writeback.c:102` | small FUSE writeback bounce buffer | None | 3 |
| `EFS_BUILD_ID_LEN` | 48 bytes | `include/efs/common.h:25` | build id wire length | None | 5 |
| `EFS_CHUNK_GROUP_SHIFT` | 6 bits | `include/efs/common.h:37` | bits in the index within a chunk group | None | 7 |
| `EFS_CHUNK_REC_PACKED_REF_BYTES` | 96 bytes | `include/efs/protocol.h:1764` | chunk rec packed ref size | None | 1 |
| `EFS_CHUNK_SIZE` | `EFS_DEFAULT_CHUNK_SIZE` bytes | `include/efs/common.h:32` | chunk size | None | 35 |
| `EFS_CLOSE_STEP_VALUE` | 36 bytes | `include/efs/session.h:185` | close step value size | None | 24 |
| `EFS_DATA_PROVE_TICKET_LEN` | 152 bytes | `include/efs/protocol.h:1055` | data prove ticket wire length | None | 2 |
| `EFS_DCACHE_ENTRY_BUDGET` | 1,024 bytes | `src/client/client_internal.h:25` | dirty cache metadata budget per entry | None | 9 |
| `EFS_DEFAULT_CHUNK_SIZE` | `(128 * 1024)` bytes | `include/efs/common.h:29` | default chunk size | None | 14 |
| `EFS_DEFAULT_SHARD_BITS` | 3 bits | `include/efs/common.h:105` | default shard width described for new exports | None | 0 |
| `EFS_DIROP_OPID_LEN` | 36 bytes | `include/efs/protocol.h:1736` | dirop opid wire length | None | 0 |
| `EFS_EXPIRY_FOLDERS_KEY_BYTES` | 3 bytes | `include/efs/expiry.h:52` | expiry folders key size | None | 12 |
| `EFS_EXPIRY_INDEX_BYTES` | 27 bytes | `include/efs/expiry.h:11` | expiry index size | None | 11 |
| `EFS_EXPIRY_KEY_BYTES` | 19 bytes | `include/efs/expiry.h:10` | expiry key size | None | 22 |
| `EFS_EXPIRY_POLICY_BYTES` | 40 bytes | `include/efs/expiry.h:8` | expiry policy size | None | 7 |
| `EFS_EXPIRY_RECORD_BYTES` | 320 bytes | `include/efs/expiry.h:9` | expiry record size | None | 21 |
| `EFS_FLOCK_ORDER_LEN` | 144 bytes | `include/efs/protocol.h:1724` | flock order wire length | None | 16 |
| `EFS_FLOCK_RANGE_LEN` | 16 bytes | `include/efs/protocol.h:1721` | flock range wire length | None | 13 |
| `EFS_FLOCK_WAIT_EXTRA_LEN` | 9 bytes | `include/efs/protocol.h:1716` | flock wait extra wire length | None | 3 |
| `EFS_FRAGMENT_CHECKSUM_BYTES` | 8 bytes | `include/efs/fragment_layout.h:9` | fragment checksum size | None | 3 |
| `EFS_FRAGMENT_NAME_BYTES` | 70 bytes | `include/efs/fragment_layout.h:7` | fragment name size | None | 3 |
| `EFS_FRAGMENT_NAME_CAPACITY` | `(EFS_FRAGMENT_NAME_BYTES + 1)` bytes | `include/efs/fragment_layout.h:8` | fragment name capacity size | None | 2 |
| `EFS_FRAGMENT_SIZE` | `(EFS_CHUNK_SIZE / 2)` bytes | `include/efs/common.h:33` | fragment size | None | 28 |
| `EFS_FRAG_RECORD_BYTES` | 128 bytes | `include/efs/frag_record.h:42` | frag record size | None | 15 |
| `EFS_GC_FRAG_ITEM_BYTES` | 32 bytes | `include/efs/protocol.h:566` | gc frag item size | None | 4 |
| `EFS_GETCHUNKS_REPLY_HDR_LEN` | `((uint32_t)offsetof(struct efs_msg_inode_getchunks_reply, recs))` bytes | `include/efs/protocol.h:2054` | getchunks reply hdr wire length | None | 3 |
| `EFS_HASH_SIZE` | 32 bytes | `include/efs/common.h:70` | hash size | None | 132 |
| `EFS_INODE_ROW_SIZE` | 512 bytes | `include/efs/metadata.h:312` | inode row size | None | 1 |
| `EFS_KV_APPLY_BYTES` | `(64 << 20)` bytes | `include/efs/kv.h:22` | kv apply size | None | 3 |
| `EFS_KV_CHUNK_KEY_LEN` | 24 bytes | `include/efs/kv_key.h:119` | kv chunk key wire length | None | 2 |
| `EFS_KV_DIGEST_KEY_MAX` | 320 bytes | `include/efs/protocol.h:327` | kv digest key max size | None | 5 |
| `EFS_KV_KEY_MAX` | 320 bytes | `include/efs/kv_key.h:13` | kv key max size | None | 550 |
| `EFS_KV_SHARD_BITS` | 12 bits | `include/efs/kv_key.h:11` | shard field width in KV keys | None | 28 |
| `EFS_LEASE_PENDING_VALUE_LEN` | 10 bytes | `include/efs/session.h:162` | lease pending value wire length | None | 10 |
| `EFS_LOCK_VAL` | 9 bytes | `include/efs/lock.h:20` | lock val size | None | 4 |
| `EFS_MAX_CHUNK_SIZE` | `(128 * 1024 * 1024)` bytes | `include/efs/common.h:30` | max chunk size | None | 15 |
| `EFS_MAX_FRAGMENT_SIZE` | `(EFS_MAX_CHUNK_SIZE / 2)` bytes | `include/efs/common.h:34` | max fragment size | None | 1 |
| `EFS_MAX_NAME` | 256 bytes | `include/efs/common.h:66` | max name size | None | 151 |
| `EFS_MAX_PATH` | 4,096 bytes | `include/efs/common.h:65` | max path size | None | 172 |
| `EFS_MD_APPEND_COMPLETE_ATOMIC_LEN` | 101 bytes | `include/efs/meta_cmd.h:49` | md append complete atomic wire length | None | 4 |
| `EFS_MD_DEGRADED_CLEAR_LEN` | `(1 + 1 + 8 + 8 + 8 + 4 + 1 + 1 + 4 * EFS_NUM_FRAGMENTS + EFS_SUM_SIZE * EFS_NUM_FRAGMENTS)` bytes | `include/efs/meta_cmd.h:148` | md degraded clear wire length | None | 2 |
| `EFS_MD_DEGRADED_MARK_LEN` | 34 bytes | `include/efs/meta_cmd.h:219` | md degraded mark wire length | None | 3 |
| `EFS_MD_DELEGATE_LEN` | 75 bytes | `include/efs/meta_cmd.h:242` | md delegate wire length | None | 6 |
| `EFS_MD_DELEGATION_QUERY_LEN` | 45 bytes | `include/efs/meta_cmd.h:248` | md delegation query wire length | None | 3 |
| `EFS_MD_DELEG_MIRROR_LEN` | 55 bytes | `include/efs/meta_cmd.h:241` | md deleg mirror wire length | None | 11 |
| `EFS_MD_PACK_DEGRADED_LEN` | 21 bytes | `include/efs/meta_cmd.h:214` | md pack degraded wire length | None | 3 |
| `EFS_MD_PACK_SWITCH_MEMBER_BYTES` | `(8 + 8 + EFS_HASH_SIZE + EFS_PACK_REF_BYTES)` bytes | `include/efs/pack_mapping.h:97` | md pack switch member size | None | 6 |
| `EFS_MD_PUT_ORPHAN_ACK_LEN(n)` | `(3 + (n) * (1 + EFS_PUT_TICKET_WIRE_LEN))` bytes | `include/efs/meta_cmd.h:146` | md put orphan ack wire length | None | 2 |
| `EFS_MD_PUT_ORPHAN_ACK_MAX` | `EFS_MD_PUT_ORPHAN_ACK_LEN(32)` bytes | `include/efs/meta_cmd.h:147` | md put orphan ack max size | None | 1 |
| `EFS_MD_PUT_TICKET_DRAIN_LEN` | 25 bytes | `include/efs/meta_cmd.h:230` | md put ticket drain wire length | None | 2 |
| `EFS_MD_RECOVERY_MARK_LEN` | `(1 + 8 + 8 + 8 + 4 + 1 + 1 + 4 * EFS_NUM_FRAGMENTS + EFS_SUM_SIZE * EFS_NUM_FRAGMENTS)` bytes | `include/efs/meta_cmd.h:228` | md recovery mark wire length | None | 2 |
| `EFS_MD_SESSION_CLEANUP_PROBE_LEN` | 33 bytes | `include/efs/meta_cmd.h:105` | md session cleanup probe wire length | None | 3 |
| `EFS_MD_SESS_ACK_LEN` | 34 bytes | `include/efs/meta_cmd.h:259` | md sess ack wire length | None | 5 |
| `EFS_MD_SESS_COLLECT_LEN` | 50 bytes | `include/efs/meta_cmd.h:280` | md sess collect wire length | None | 5 |
| `EFS_MD_SESS_FENCE_LOC_LEN` | 34 bytes | `include/efs/meta_cmd.h:258` | md sess fence loc wire length | None | 8 |
| `EFS_MD_SESS_HEADER_LEN` | 18 bytes | `include/efs/meta_cmd.h:249` | md sess header wire length | None | 2 |
| `EFS_MD_SESS_HOLD_LEN` | 55 bytes | `include/efs/meta_cmd.h:274` | md sess hold wire length | None | 3 |
| `EFS_MD_SESS_LEASE_EDGE_LEN` | 66 bytes | `include/efs/meta_cmd.h:291` | md sess lease edge wire length | None | 3 |
| `EFS_MEMBERSHIP_MAX_LEN` | `(11 + EFS_MAX_NODES * (15 + EFS_MEMBER_ADDR_MAX))` bytes | `include/efs/membership.h:32` | membership max wire length | None | 19 |
| `EFS_MEMBERSHIP_REPLY_HDR` | 8 bytes | `include/efs/protocol.h:389` | membership reply hdr size | None | 4 |
| `EFS_MEMBER_ADDR_MAX` | 63 bytes | `include/efs/membership.h:31` | member addr max size | None | 10 |
| `EFS_META_ALLOC_BYTES` | 8 bytes | `include/efs/meta_apply.h:27` | meta alloc size | None | 9 |
| `EFS_META_APPEND_ATOMIC_MAX` | `(45+(EFS_META_LANES+4)*(9+EFS_KV_KEY_MAX+2*EFS_OPID_VAL_MAX))` bytes | `include/efs/meta_apply.h:199` | atomic append completion payload | None | 3 |
| `EFS_META_DEGRADED_VAL` | `(8 + 4 + 4 * EFS_NUM_FRAGMENTS + EFS_SUM_SIZE * EFS_NUM_FRAGMENTS)` bytes | `include/efs/meta_apply.h:1414` | meta degraded val size | None | 18 |
| `EFS_META_DENT_BYTES` | 20 bytes | `include/efs/meta_apply.h:26` | meta dent size | None | 52 |
| `EFS_META_FENCE_BYTES` | `(24 + 24 * EFS_FENCE_HISTORY_MAX)` bytes | `include/efs/meta_apply.h:34` | meta fence size | None | 15 |
| `EFS_META_FENCE_PREPARE_BYTES` | 65 bytes | `include/efs/meta_apply.h:300` | meta fence prepare size | None | 4 |
| `EFS_META_FRAGMENT_SIZE` | `(EFS_META_PAGE_SIZE / 2)` bytes | `include/efs/common.h:45` | meta fragment size | None | 1 |
| `EFS_META_GC_VAL` | `(4 * EFS_NUM_FRAGMENTS + 4 + EFS_SUM_SIZE * EFS_NUM_FRAGMENTS)` bytes | `include/efs/meta_apply.h:1407` | meta gc val size | None | 26 |
| `EFS_META_INO_BYTES` | 128 bytes | `include/efs/meta_apply.h:25` | meta ino size | None | 41 |
| `EFS_META_LANE_AUTHORITY_BYTES` | 32 bytes | `include/efs/meta_apply.h:70` | meta lane authority size | None | 7 |
| `EFS_META_LANE_BOOTSTRAP_BYTES` | `(80 + EFS_META_FENCE_BYTES)` bytes | `include/efs/meta_apply.h:81` | meta lane bootstrap size | None | 6 |
| `EFS_META_LANE_BYTES` | 96 bytes | `include/efs/meta_apply.h:28` | meta lane size | None | 14 |
| `EFS_META_PAGE_SIZE` | `(128 * 1024)` bytes | `include/efs/common.h:44` | meta page size | None | 2 |
| `EFS_META_PIN_DIGEST` | 16 bytes | `include/efs/meta_apply.h:1309` | fixed digest carried by a publication pin | None | 11 |
| `EFS_META_PIN_WIRE_MAX` | `(1 + 16 + 1 + 4 * EFS_TXN_MAX_PART + EFS_META_PIN_DIGEST + 8 + 8 * EFS_META_LANES)` bytes | `include/efs/meta_apply.h:1343` | encoded metadata publication pin | None | 6 |
| `EFS_META_REAP_KEY_MAX` | 31 bytes | `include/efs/meta_apply.h:1522` | meta reap key max size | None | 4 |
| `EFS_META_REAP_VAL` | 16 bytes | `include/efs/meta_apply.h:1481` | meta reap val size | None | 13 |
| `EFS_META_SETATTR_COMMAND_LEN` | `(41 + EFS_OPID_UUID_LEN + 4 + 16 + 8)` bytes | `include/efs/meta_setattr_command.h:14` | meta setattr command wire length | None | 3 |
| `EFS_META_SYMLINK_MAX` | 4,095 bytes | `include/efs/meta_apply.h:692` | meta symlink max size | None | 11 |
| `EFS_MIN_CHUNK_SIZE` | `(128 * 1024)` bytes | `include/efs/common.h:28` | min chunk size | None | 10 |
| `EFS_MSG_MAX_LEN` | `(3072 * 1024 * 1024)` bytes | `include/efs/protocol.h:25` | msg max wire length | None | 6 |
| `EFS_OPID_BITMAP_BITS` | 64 bits | `include/efs/opid.h:19` | operation ID window bitmap width | None | 7 |
| `EFS_OPID_UUID_LEN` | 16 bytes | `include/efs/opid.h:18` | opid uuid wire length | None | 471 |
| `EFS_OPID_VAL_MAX` | 512 bytes | `include/efs/opid.h:82` | opid val max size | None | 56 |
| `EFS_OPID_WIRE_LEN` | 36 bytes | `include/efs/opid.h:37` | opid wire wire length | None | 70 |
| `EFS_PACK_CANDIDATE_KEY_BYTES` | 19 bytes | `include/efs/pack_mapping.h:192` | pack candidate key size | None | 14 |
| `EFS_PACK_CANDIDATE_VAL_BYTES` | 16 bytes | `include/efs/pack_mapping.h:193` | pack candidate val size | None | 9 |
| `EFS_PACK_DEGRADED_VAL` | 4 bytes | `include/efs/pack_mapping.h:134` | pack degraded val size | None | 9 |
| `EFS_PACK_HEADER_BYTES` | 96 bytes | `include/efs/packed_segment.h:12` | pack header size | None | 20 |
| `EFS_PACK_LEDGER_HEADER` | 160 bytes | `include/efs/pack_ledger.h:29` | pack ledger header size | None | 8 |
| `EFS_PACK_LEDGER_MAX_BYTES` | `(EFS_PACK_LEDGER_HEADER + EFS_PACK_LEDGER_RECORD * EFS_PACK_MAX_RECORDS + EFS_HASH_SIZE)` bytes | `include/efs/pack_ledger.h:31` | pack ledger max size | None | 4 |
| `EFS_PACK_LEDGER_RECORD` | 37 bytes | `include/efs/pack_ledger.h:30` | pack ledger record size | None | 7 |
| `EFS_PACK_MAX_PAYLOAD` | 16,384 bytes | `include/efs/packed_segment.h:17` | pack max payload size | None | 5 |
| `EFS_PACK_OBJECT_HEADER` | 128 bytes | `include/efs/pack_mapping.h:26` | pack object header size | None | 8 |
| `EFS_PACK_OBJECT_KEY_BYTES` | 19 bytes | `include/efs/pack_mapping.h:25` | pack object key size | None | 21 |
| `EFS_PACK_OBJECT_MAX_BYTES` | `(EFS_PACK_OBJECT_HEADER + EFS_PACK_LEDGER_MAX_BYTES + EFS_HASH_SIZE)` bytes | `include/efs/pack_mapping.h:27` | pack object max size | None | 16 |
| `EFS_PACK_OBJECT_READ_BYTES` | `(128 + EFS_PACK_LEDGER_MAX_BYTES + EFS_HASH_SIZE)` bytes | `include/efs/protocol.h:576` | pack object read size | None | 2 |
| `EFS_PACK_RECORD_BYTES` | 72 bytes | `include/efs/packed_segment.h:13` | pack record size | None | 18 |
| `EFS_PACK_REF_BYTES` | 96 bytes | `include/efs/packed_segment.h:14` | pack ref size | None | 28 |
| `EFS_PACK_THRESHOLD` | 16,384 bytes | `include/efs/pack_mapping.h:169` | largest file eligible for packing | None | 4 |
| `EFS_PACK_UNINDEX_ITEM_BYTES` | 32 bytes | `include/efs/pack_mapping.h:199` | pack unindex item size | None | 5 |
| `EFS_PACK_V1_MAX_PAYLOAD` | 4,096 bytes | `include/efs/packed_segment.h:11` | pack v1 max payload size | None | 1 |
| `EFS_PUB_PIN_LEN` | 61 bytes | `include/efs/meta_apply.h:1182` | pub pin wire length | None | 6 |
| `EFS_PUB_STAGE_LEN` | `(138 + EFS_NUM_FRAGMENTS * (4 + EFS_SUM_SIZE))` bytes | `include/efs/meta_apply.h:1178` | pub stage wire length | None | 18 |
| `EFS_PUB_STAGE_PREPARE_LEN` | `(EFS_PUB_STAGE_LEN + 16)` bytes | `include/efs/meta_apply.h:1181` | pub stage prepare wire length | None | 5 |
| `EFS_PUT_HEADER_LEN` | 160 bytes | `include/efs/protocol.h:944` | put header wire length | None | 2 |
| `EFS_PUT_ORPHAN_DELETE_LEN(n)` | `(8 + (n) * EFS_PUT_ORPHAN_ITEM_LEN)` bytes | `include/efs/protocol.h:397` | put orphan delete wire length | None | 3 |
| `EFS_PUT_ORPHAN_ITEM_LEN` | `(4 + 152)` bytes | `include/efs/protocol.h:396` | put orphan item wire length | None | 3 |
| `EFS_PUT_ORPHAN_KEY_LEN` | 53 bytes | `include/efs/put_ticket.h:82` | put orphan key wire length | None | 10 |
| `EFS_PUT_REPLY_LEN` | 27 bytes | `include/efs/protocol.h:32` | put reply wire length | None | 13 |
| `EFS_PUT_STREAM_KEY_LEN` | 25 bytes | `include/efs/put_ticket.h:111` | put stream key wire length | None | 13 |
| `EFS_PUT_TICKET_BODY_LEN` | 108 bytes | `include/efs/put_ticket.h:29` | put ticket body wire length | None | 1 |
| `EFS_PUT_TICKET_KEY_LEN` | 51 bytes | `include/efs/put_ticket.h:25` | put ticket key wire length | None | 9 |
| `EFS_PUT_TICKET_VAL_LEN` | 124 bytes | `include/efs/put_ticket.h:28` | put ticket val wire length | None | 22 |
| `EFS_PUT_TICKET_WIRE_LEN` | 152 bytes | `include/efs/put_ticket.h:46` | put ticket wire wire length | None | 53 |
| `EFS_PUT_UPLOAD_HEADER_LEN` | `(8 + EFS_PUT_TICKET_WIRE_LEN)` bytes | `include/efs/put_upload.h:11` | put upload header wire length | None | 10 |
| `EFS_QUERY_MAX_OUTPUT` | `(16 << 20)` bytes | `include/efs/protocol.h:1232` | query max output size | None | 2 |
| `EFS_RAFT_AE_BYTES` | `(1024 * 1024)` bytes | `include/efs/raft.h:108` | raft ae size | None | 7 |
| `EFS_RAFT_SNAP_BYTES` | `(512 << 20)` bytes | `include/efs/raft.h:180` | raft snap size | None | 3 |
| `EFS_RAFT_SNAP_CHUNK` | `(4 * 1024 * 1024)` bytes | `include/efs/raft.h:109` | raft snap chunk size | None | 3 |
| `EFS_RDMA_BUFSZ` | `(84 * 1024)` bytes | `include/efs/rdma.h:23` | RDMA transport buffer | None | 1 |
| `EFS_RDMA_INLINE_MAX` | 256 bytes | `include/efs/rdma.h:26` | maximum inline RDMA payload | None | 1 |
| `EFS_RDMA_ZC_MIN` | 4,096 bytes | `include/efs/rdma.h:68` | minimum transfer size for RDMA zero-copy | None | 0 |
| `EFS_READDIR_REPLY_MAX_BYTES` | `(72 * 1024)` bytes | `include/efs/protocol.h:1507` | readdir reply max size | None | 2 |
| `EFS_REBUILD_MARK_LEN` | `(8 + 8 + 8 + 4 + 1 + 1 + 4 * EFS_NUM_FRAGMENTS + EFS_SUM_SIZE * EFS_NUM_FRAGMENTS)` bytes | `include/efs/protocol.h:399` | rebuild mark wire length | None | 15 |
| `EFS_REBUILD_PUT_HEADER_LEN` | `(4 + EFS_REBUILD_MARK_LEN)` bytes | `include/efs/protocol.h:401` | rebuild put header wire length | None | 5 |
| `EFS_RECOVERY_CURSOR_MAX` | 64 bytes | `include/efs/protocol.h:371` | encoded recovery cursor key | None | 10 |
| `EFS_RECOVERY_SEGMENT_REC_LEN` | `(4 + 8 + 8 + 4 + 4 + 32)` bytes | `include/efs/protocol.h:369` | recovery segment rec wire length | None | 4 |
| `EFS_REPORT_PUBID_LEN` | 16 bytes | `include/efs/protocol.h:2125` | report pubid wire length | None | 10 |
| `EFS_REPORT_SESSION_LEN` | 20 bytes | `include/efs/protocol.h:2119` | report session wire length | None | 16 |
| `EFS_RMSG_ENVELOPE` | 32 bytes | `include/efs/rdma_message.h:9` | rmsg envelope size | None | 15 |
| `EFS_RMSG_LOGICAL_MAX` | `(128 * 1024 * 1024)` bytes | `include/efs/rdma_message.h:17` | maximum logical RDMA message | None | 2 |
| `EFS_RMSG_PLACE_HDR` | 32 bytes | `include/efs/rdma_message.h:46` | rmsg place hdr size | None | 2 |
| `EFS_RMSG_SETUP_BYTES` | 72 bytes | `include/efs/rdma_message.h:15` | rmsg setup size | None | 8 |
| `EFS_SEGMENT_ALIGNMENT` | `(8 * 1024)` bytes | `include/efs/erasure.h:37` | segment alignment size | None | 19 |
| `EFS_SEGMENT_AUDIT_HEADER` | 16 bytes | `include/efs/protocol.h:553` | segment audit header size | None | 10 |
| `EFS_SEGMENT_AUDIT_ITEM` | 32 bytes | `include/efs/protocol.h:554` | segment audit item size | None | 5 |
| `EFS_SEGMENT_AUDIT_REPLY` | 24 bytes | `include/efs/protocol.h:555` | segment audit reply size | None | 7 |
| `EFS_SEGMENT_GET_HEADER` | 24 bytes | `include/efs/protocol.h:562` | segment get header size | None | 4 |
| `EFS_SEGMENT_GET_REPLY` | 16 bytes | `include/efs/protocol.h:563` | segment get reply size | None | 23 |
| `EFS_SEGMENT_MAX_SIZE` | `EFS_MIN_CHUNK_SIZE` bytes | `include/efs/erasure.h:38` | segment max size | None | 25 |
| `EFS_SEGMENT_PUT_HEADER` | 32 bytes | `include/efs/protocol.h:536` | segment put header size | None | 13 |
| `EFS_SESSION_BITMAP` | 512 bytes | `include/efs/session.h:15` | session bitmap storage | None | 13 |
| `EFS_SESSION_BITS` | 4,096 bits | `include/efs/session.h:14` | session bitmap capacity | None | 54 |
| `EFS_SESSION_VAL` | 1,032 bytes | `include/efs/session.h:18` | session val size | None | 6 |
| `EFS_SESS_LOCAL_VAL` | 28 bytes | `include/efs/session.h:20` | sess local val size | None | 27 |
| `EFS_SESS_WIRE_LEN` | 20 bytes | `include/efs/protocol.h:1725` | sess wire wire length | None | 11 |
| `EFS_SETTINGS_PAGE` | 8,192 bytes | `include/efs/protocol.h:356` | settings page size | None | 1 |
| `EFS_SIM_CHUNK` | `EFS_MIN_CHUNK_SIZE` bytes | `include/efs/sim.h:22` | sim chunk size | None | 11 |
| `EFS_STATS_TEXT` | 2,048 bytes | `src/client/efs_fuse/support.h:46` | FUSE stats text buffer | None | 1 |
| `EFS_SUM_SIZE` | 8 bytes | `include/efs/common.h:73` | sum size | None | 287 |
| `EFS_TELEMETRY_BYTES` | 16,384 bytes | `include/efs/telemetry.h:9` | telemetry size | None | 3 |
| `EFS_TXN_BASE_VALUE_MAX` | `(24 + 24 * EFS_FENCE_HISTORY_MAX)` bytes | `include/efs/txn.h:34` | txn base value max size | None | 3 |
| `EFS_TXN_DECISION_LIVE_MAX` | `(2 + 4 * EFS_TXN_MAX_PART)` bytes | `include/efs/txn.h:358` | txn decision live max size | None | 5 |
| `EFS_TXN_GUARD_WIRE` | 8 bytes | `include/efs/txn.h:143` | txn guard wire size | None | 3 |
| `EFS_TXN_ID_LEN` | 16 bytes | `include/efs/txn.h:19` | txn id wire length | None | 38 |
| `EFS_TXN_PARTS_BYTES` | `(1 + 4 * EFS_TXN_MAX_PART)` bytes | `include/efs/txn.h:33` | txn parts size | None | 11 |
| `EFS_TXN_PREPARE_MAX` | `(18 + EFS_TXN_PARTS_BYTES + 2 + EFS_KV_KEY_MAX + 13 + 2 * EFS_TXN_VALUE_MAX)` bytes | `include/efs/txn.h:39` | txn prepare max size | None | 11 |
| `EFS_TXN_RECORD_MAX` | `(16 + EFS_TXN_PARTS_BYTES + 14 + EFS_TXN_VALUE_MAX)` bytes | `include/efs/txn.h:37` | txn record max size | None | 4 |
| `EFS_TXN_VALUE_MAX` | 4,095 bytes | `include/efs/txn.h:36` | txn value max size | None | 20 |
| `EFS_VERSION_REPLY_LEN` | 128 bytes | `include/efs/protocol.h:1191` | version reply wire length | None | 3 |
| `EFS_VIRTUAL_OPEN_BYTES` | `(64 << 20)` bytes | `src/client/efs_fuse/support.c:397` | total bytes held by open virtual files | None | 1 |
| `EFS_WIRE_RAFT_HDR_LEN` | 80 bytes | `include/efs/wire.h:57` | wire raft hdr wire length | None | 52 |
| `EFS_WIRE_RAFT_MAX_CMD` | `(4 * 1024 * 1024)` bytes | `include/efs/wire.h:58` | wire raft max cmd size | None | 4 |
| `EFS_XATTR_BLOB_MAX` | 16,384 bytes | `include/efs/meta_cmd.h:371` | xattr blob max size | None | 13 |
| `EFS_XATTR_NAME_MAX` | 255 bytes | `include/efs/meta_cmd.h:369` | xattr name max size | None | 10 |
| `EFS_XATTR_VALUE_MAX` | 4,096 bytes | `include/efs/meta_cmd.h:370` | xattr value max size | None | 11 |
| `LL_READ_BUF_MAX` | `(16 << 20)` bytes | `src/client/efs_fuse/ll_run.c:291` | low-level read buffer allocation | None | 2 |
| `META_NAME_LEN` | 64 bytes | `src/client/efs_bench.c:649` | metadata benchmark name buffer | None | 3 |
| `META_PATH_LEN` | 256 bytes | `src/client/efs_bench.c:648` | metadata benchmark path buffer | None | 1 |
| `OFF_MAX` | `((off_t)(((unsigned long long)1 << (sizeof(off_t) * 8 - 1)) - 1))` bytes | `src/client/efs_fuse/plock_init.h:32` | largest POSIX lock range endpoint representable by off_t | None | 9 |
| `PP_HEADER` | 16 words | `src/client/put_phase_layout.h:6` | PUT phase diagnostic header | None | 1 |
| `PP_WORDS` | 128 words | `src/client/put_phase_layout.h:5` | PUT phase diagnostic slot layout | None | 5 |
| `REPORT_PRESSURE_RECORD_BYTES` | 2,048 bytes | `src/client/write.c:1628` | pressure-accounted bytes per record | None | 4 |
| `SLAB_BYTES` | `((uint64_t)BUF_SLAB_N * EFS_CHUNK_SIZE)` bytes | `src/client/bufpool.c:19` | buffer slab allocation | None | 10 |
