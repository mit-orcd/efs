# Compiled client and member limits

Source snapshot `f3ef950d96c3d615e9942f61d5509883f5839c8d`. This inventory covers named sizes,
bounds and counts matching `MAX`, `CAP`, `LIMIT`, `SIZE` or `COUNT` in production
`src/` and `include/`, including fixed buffer sizes, batch bounds and compile-time aliases.
Protocol flags, status codes, sentinels, field offsets, reserved IDs, tests, simulation
and benchmarks are outside the inventory. Numeric lengths are bytes unless a different
unit is shown. For internal limits, the outcome column gives the response at the
cited code boundary. Settings can select smaller operating values where noted.
Cluster and mount checks were **NOTRUN** because this is a source-reading task.

| Name | Compiled value and unit | Definition | Check or use | Outcome | Setting |
| --- | --- | --- | --- | --- | --- |
| `ABANDON_MAX` | 64 objects per pass | `src/meta/pack_mapping.c:122` | `src/meta/pack_mapping.c:128`, `src/meta/pack_mapping.c:165` | Clamps the requested abandonment page size. | No |
| `ALLOC_SKIP_MAX` | 4096 candidate inode IDs | `src/meta/meta_apply/init.c:54` | `src/meta/meta_apply/init.c:66` | Bounds allocator probing per invocation. | No |
| `BUFPOOL_MAX_FREE` | 16,384 buffer pointers | `src/client/bufpool.c:18` | `src/client/bufpool.c:20` | Static free-list size derived from slab geometry. | No |
| `BUF_SLAB_MAX` | 64 slabs | `src/client/bufpool.c:17` | `src/client/bufpool.c:621`, `src/client/bufpool.c:18` | Pool stops adding slabs and falls through to other allocation handling. | Yes, memory budget can apply earlier |
| `CAP` | 11 apply items | `src/meta/meta_apply/chunk.c:430` | `src/meta/meta_apply/chunk.c:518`, `src/server/raft_host.c:768` | Bounds atomic apply item workspace for a chunk update. | No |
| `CHUNK_VAL_MAX` | 752 bytes | `src/meta/meta_apply/apply_internal.h:52` | `src/meta/meta_apply/tsweep.c:41`, `src/meta/meta_apply/tsweep.c:20` | Bounds chunk row scratch reads and sweep collection. | No |
| `COLLECT_RETRY_MAX_MS` | 60,000 ms | `src/client/inode_rpc.c:5684` | `src/client/inode_rpc.c:5756` | Retry delay saturates at this interval. | No |
| `DEC_STATE_MAX` | 24 bytes | `src/meta/txn.c:1445` | `src/meta/txn.c:1487`, `src/meta/txn.c:1490` | Decision row decoder accepts 8 or 24 bytes. | No |
| `DGOBJ_CAP` | 2,097,152 slots | `src/client/write.c:5183` | `src/client/write.c:5249` | Stops growing the degraded-object table and declines insertion at its load threshold. | No |
| `DG_SCAN_MAX` | 256 records | `src/server/raft_host.c:14166` | `src/server/raft_host.c:14216`, `src/server/raft_host.c:14175` | Stops degraded-object scan collection for this pass. | No |
| `DIRTY_HEAP_MAX` | 16 MiB | `src/meta/query_disk_incremental.h:5` | `src/meta/query_disk_incremental.h:127` | Caps the growing directory heap and can stop incremental processing. | No |
| `DIRTY_MAX` | 1024 entries | `src/meta/query_disk_incremental.h:4` | `src/meta/query_disk_incremental.h:17`, `src/meta/query_disk_incremental.h:590` | Initial inline directory array grows on demand. | No |
| `DIR_TX_SCAN_MAX` | 256 candidates per stream | `src/meta/meta_apply/readdir.c:135` | `src/meta/meta_apply/readdir.c:213`, `src/meta/meta_apply/readdir.c:139` | Clamps per-stream scan budget and uses lookahead. | No |
| `DROP_MAX` | 32 keys per pass | `src/meta/lock.c:8` | `src/meta/session.c:1135`, `src/meta/lock.c:557` | Stops collection and marks more cleanup work. | No |
| `DROP_MAX` | 32 keys per pass | `src/meta/session.c:1105` | `src/meta/session.c:1135`, `src/meta/lock.c:557` | Stops collection when full so cleanup can resume. | No |
| `DROP_RSV_MAX` | 32 reservations | `src/meta/meta_apply/append.c:1704` | `src/meta/meta_apply/append.c:1733`, `src/meta/meta_apply/append.c:1709` | Marks batch full and leaves remaining cleanup for later. | No |
| `EDGE_WINDOW_MAX` | 973 bytes | `src/meta/session.c:1191` | `src/meta/session.c:1224`, `src/meta/session.c:1464` | Sizes replay window buffers used for KV reads. | No |
| `EFS_APPEND_HOLDERS_MAX` | 8 holders | `include/efs/opid.h:106` | `src/mgmt/efs_mgmt.c:2923`, `src/client/inode_rpc.c:2394` | Client rejects oversized replies with EFS_ERR_PROTO. | No |
| `EFS_AQ_MAX` | 256 queued appends | `src/server/append_queue.h:23` | `src/server/append_queue.c:73–90` | Queue first expires old entries and returns -1 if no slot opens. | No |
| `EFS_CHUNK_DELTA_MAX` | 8 spans | `include/efs/metadata.h:26` | `src/meta/metadata.c:3721`, `src/meta/metadata.c:3755` | Metadata rejects over-limit input with EFS_ERR_INVAL and full insertion with EFS_ERR_NOMEM. | No |
| `EFS_CHUNK_GROUP_SIZE` | 64 chunks | `include/efs/common.h:38` | `src/client/read.c:2566`, `src/client/inode_rpc.c:3894` | Groups address space and bounds cross-group fetches; grouped prefetch skips cross-group spans. | No |
| `EFS_CHUNK_SIZE` | 128 KiB | `include/efs/common.h:32` | `src/client/bufpool.c:19,73` | Compile-time default used in buffer slab geometry. | See EFS_DEFAULT_CHUNK_SIZE |
| `EFS_DATA_COMMIT_HISTORY_MAX` | 168 records | `include/efs/protocol.h:1030` | `include/efs/protocol.h:1037`, `src/server/handler.c:985` | Status parser rejects a larger history. | No |
| `EFS_DATA_PROVE_MAX` | 32 proofs | `include/efs/protocol.h:1056` | `src/server/put_upload.c:279`, `src/server/store.c:3179` | Client splits work and store returns EFS_ERR_INVAL for a larger batch. | No |
| `EFS_DEFAULT_CHUNK_SIZE` | 128 KiB | `include/efs/common.h:29` | `src/server/server_internal.h:262–264` | Fallback data geometry when no valid per-export size is set. | Yes, chunk size within bounds |
| `EFS_DIRTY_RANGE_MAX` | 32 ranges | `include/efs/dirty_ranges.h:11` | `include/efs/dirty_ranges.h:21`, `include/efs/dirty_ranges.h:88` | Insertion of a 33rd range returns EFS_ERR_BUSY without installing it. | No |
| `EFS_DISC_ANSWER_MAX` | 145 bytes | `src/server/discovery.h:32` | `src/server/discovery.c:211` | Sizes the discovery answer buffer. | No |
| `EFS_DISC_MAX_TARGETS` | 16 endpoints | `src/server/discovery.h:33` | `src/server/efsd.c:798`, `src/server/efsd.c:811` | Discovery returns at most the supplied target array capacity. | No |
| `EFS_EVICT_TABS_MAX` | 256 tables | `include/efs/metadata.h:444` | `src/meta/metadata.c:2221`, `src/meta/metadata.c:2238` | Client eviction uses the alternative path if its table collection overflows. | No |
| `EFS_EXPIRY_PAGE_MAX` | 64 rows | `include/efs/expiry.h:12` | `src/meta/expiry.c:166`, `include/efs/expiry.h:38` | Returns one page with more set when another candidate is seen. | No |
| `EFS_FENCE_HISTORY_MAX` | 32 history entries | `include/efs/fence_view.h:11` | `src/server/raft_host.c:2712`, `src/meta/meta_apply/rows.c:391` | Fence decoder returns EFS_ERR_PROTO when count exceeds capacity. | No |
| `EFS_FENCE_PART_MAX` | 9 parts | `include/efs/fence_view.h:12` | `src/meta/metadata.c:3684`, `include/efs/fence_view.h:130` | Read-view preparation rejects larger input with EFS_ERR_INVAL. | No |
| `EFS_FRAGMENT_NAME_CAPACITY` | 71 bytes including NUL | `include/efs/fragment_layout.h:8` | `src/common/fragment_layout.c:30`, `include/efs/fragment_layout.h:30` | Required output array size for fragment naming. | No |
| `EFS_FRAGMENT_SIZE` | 64 KiB | `include/efs/common.h:33` | `src/bench/bench_local.c:290`, `src/bench/bench_local.c:304` | Fragment geometry for the default chunk size. | Derived from effective chunk size on variable-size paths |
| `EFS_GC_FRAG_BATCH_MAX` | 1024 items | `include/efs/protocol.h:565` | `src/server/handler.c:750` | Handler returns an invalid-request error for an oversized batch. | No |
| `EFS_GC_INODE_BATCH_MAX` | 1024 items | `include/efs/protocol.h:593` | `src/server/handler.c:649` | Handler returns an invalid-request error for an oversized batch. | No |
| `EFS_GC_SEGMENT_BATCH_MAX` | 256 segments | `include/efs/protocol.h:564` | `src/server/raft_host.c:11575`, `src/server/raft_host.c:11663` | Bounds retire pages and rejects excess work in one request. | No |
| `EFS_GETCHUNKS_MAX` | 64 chunks per reply | `include/efs/protocol.h:2030` | `src/server/raft_host.c:34839`, `src/server/handler.c:1513` | Server clamps requested count and handler rejects oversized result. | Yes, smaller requested count |
| `EFS_HANDLER_TLS_MAX` | 1 MiB | `src/server/handler.c:38` | `src/server/handler.c:239` | Larger payloads use a separate allocation. | No |
| `EFS_HASH_SIZE` | 32 bytes | `include/efs/common.h:70` | `src/common/packed_segment.c:180` | Fixed record checksum field used by the record codec. | No |
| `EFS_INODE_ROW_SIZE` | 512 bytes | `include/efs/metadata.h:312` | `include/efs/metadata.h:313` | Sizes the fixed inode slab geometry. | No |
| `EFS_KV_DIGEST_KEY_MAX` | 320 bytes | `include/efs/protocol.h:327` | `src/mgmt/efs_mgmt.c:1196`, `src/server/raft_host.c:19662` | Digest RPC rejects invalid cursor or key length. | No |
| `EFS_KV_KEY_MAX` | 320 bytes | `include/efs/kv_key.h:13` | `src/bench/kv_ops.c:46`, `src/kv/kv_key.c:24` | Common key encoder returns EFS_ERR_INVAL above limit. | No |
| `EFS_LOCK_CAP` | 32 lock records | `include/efs/lock.h:19` | `src/meta/lock.c:408`, `src/meta/lock.c:466` | Metadata apply returns EFS_ERR_NOLCK, encoded as INODE_RPC_LOCK_LIMIT. | No |
| `EFS_LOCK_EXC_MAX` | 16 sequences per request | `include/efs/lock.h:21` | `src/server/raft_host.c:3759`, `src/server/raft_host.c:3761` | Pack rejects excess with EFS_ERR_INVAL and apply reports EFS_ERR_UNSUPPORTED. | No |
| `EFS_LOOKUP_PATH_MAX_DEPTH` | 64 components per RPC | `include/efs/protocol.h:1331` | `src/server/raft_host.c:35214`, `src/client/ops.c:1627` | Client splits path traversal into RPCs and server stops after a bounded prefix. | No |
| `EFS_MAX_CHUNK_SIZE` | 128 MiB | `include/efs/common.h:30` | `src/server/raft_host.c:14713`, `src/server/raft_host.c:31322` | Chunk geometry validation rejects larger sizes. | Yes, chunk size within bounds |
| `EFS_MAX_EXPORTS` | 16 exports | `include/efs/common.h:64` | `src/server/store.c:234`, `src/server/server_internal.h:68` | Export allocator returns NULL when out of slots. | No |
| `EFS_MAX_FRAGMENT_SIZE` | 64 MiB | `include/efs/common.h:34` | `src/common/checksum.c:88` | Oversized fragment checksum request writes a zero sum. | No |
| `EFS_MAX_NAME` | 256 bytes of storage including NUL | `include/efs/common.h:66` | `src/client/inode_rpc.c:2042` | Inode create RPC returns EFS_ERR_INVAL when the name has no terminator within 256 bytes. | No |
| `EFS_MAX_NODES` | 16 members | `include/efs/common.h:55` | `src/common/membership.c:172–175` | Membership addition returns EFS_ERR_INVAL for a seventeenth member. | Yes, membership can be smaller |
| `EFS_MAX_PATH` | 4096 bytes of storage including NUL | `include/efs/common.h:65` | `src/client/efs_fuse/namespace.c:666` | FUSE symlink entry rejects a longer encoded target with ENAMETOOLONG. | No |
| `EFS_MAX_QUERY_USERS` | 256 user records | `include/efs/protocol.h:1208` | `include/efs/protocol.h:1279` | Sizes the fixed query statistics report array. | No |
| `EFS_MAX_STORAGE_PATHS` | 24 roots per member | `include/efs/common.h:69` | `src/server/efsd.c:123–127` | Server CLI reports too many --storage paths and refuses excess input. | Yes, choose up to 24 roots |
| `EFS_MAX_WRITERS` | 64 writers per path | `src/server/server_internal.h:53` | `src/bench/bench_local.c:1226`, `src/server/writer.c:138` | CLI rejects larger counts and pool setup clamps to the ceiling. | Yes, --writers sets the count within the ceiling |
| `EFS_MAX_WRITERS_PER_PATH` | 64 writers per path | `src/server/server_internal.h:54` | `src/server/efsd.c:1451` | Alias for EFS_MAX_WRITERS. | Same as EFS_MAX_WRITERS |
| `EFS_MD_PUT_ORPHAN_ACK_MAX` | 4899 bytes | `include/efs/meta_cmd.h:147` | `src/server/raft_host.c:14912` | Sizes the acknowledgment command buffer. | No |
| `EFS_MD_TRUNC_SWEEP_LANES_MAX` | 16 lanes per entry | `include/efs/meta_cmd.h:328` | `src/server/raft_host.c:2714`, `src/server/raft_host.c:14070` | Host splits sweep batches and decode returns EFS_ERR_PROTO above limit. | No |
| `EFS_MD_TXN_BATCH_MAX` | 96 commands per entry | `include/efs/meta_cmd.h:231` | `src/server/raft_host.c:12226`, `src/server/raft_host.c:23353` | Closes full batch and starts a new one. | No |
| `EFS_MEMBERSHIP_MAX_LEN` | 1259 bytes | `include/efs/membership.h:32` | `src/common/member_view.c:47`, `src/meta/meta_apply/init.c:456` | Membership reply decoding returns EFS_ERR_DECODE above length. | No |
| `EFS_MEMBER_ADDR_MAX` | 63 bytes | `include/efs/membership.h:31` | `src/server/raft_host.c:17328`, `src/server/member_store.c:98` | Member record encoder returns EFS_ERR_INVAL above length. | No |
| `EFS_META_APPEND_ATOMIC_MAX` | 92,049 bytes | `include/efs/meta_apply.h:199` | `src/meta/append_plan.c:944`, `src/server/raft_host.c:24558` | Atomic append decoder returns EFS_ERR_INVAL on oversized input. | No |
| `EFS_META_APPEND_CATCHUP_MAX` | 32,766 reservations | `include/efs/meta_apply.h:174` | `src/server/raft_host.c:3294`, `src/server/raft_host.c:30843` | Catch-up rejects a larger limit and resolve returns EFS_ERR_OVERFLOW above the open count bound. | No |
| `EFS_META_APPEND_COMPLETE_MAX` | 8 reservations | `include/efs/meta_apply.h:170` | `src/meta/append_plan.c:317`, `src/meta/append_plan.c:383` | Direct completion rejects a larger count with EFS_ERR_INVAL. | No |
| `EFS_META_FRAGMENT_SIZE` | 64 KiB | `include/efs/common.h:45` | `src/server/server_internal.h:262` | Returned as fragment geometry for metadata objects. | No |
| `EFS_META_GC_ACK_MAX` | 128 items | `include/efs/meta_apply.h:1542` | `src/server/raft_host.c:3254`, `src/meta/meta_apply/sweep.c:600` | Direct apply returns EFS_ERR_INVAL above limit. | No |
| `EFS_META_MAX_SHARDS` | 4096 shards | `include/efs/common.h:92` | `src/meta/metadata.c:2516`, `include/efs/common.h:194` | Metadata shard lookup returns NULL beyond the configured count or ceiling. | Yes, lower shard count |
| `EFS_META_PAGE_SIZE` | 128 KiB | `include/efs/common.h:44` | `include/efs/metadata.h:313`, `include/efs/common.h:45` | Fixed page geometry used in inode slab layout. | No |
| `EFS_META_PATH_MAX` | 64 components | `include/efs/meta_apply.h:667` | `src/sim/sim_raft.c:1341`, `src/meta/meta_apply/lookup.c:359` | Local metadata path lookup caps each traversal. | No |
| `EFS_META_PIN_WIRE_MAX` | 1130 bytes | `include/efs/meta_apply.h:1343` | `src/server/raft_host.c:28394` | Sizes pin guard encoding workspace. | No |
| `EFS_META_PUBLICATION_MAX_RECEIPTS` | 64 receipts | `include/efs/meta_apply.h:1145` | `src/common/publication_ack.c:35`, `src/client/publication_writeback.c:24` | Ack queue returns EFS_ERR_BUSY when full. | No |
| `EFS_META_REAP_BATCH_MAX` | 8 items | `include/efs/meta_apply.h:1521` | `src/server/raft_host.c:2863`, `src/meta/meta_apply/sweep.c:375` | Collector stops on a full batch and apply rejects excess. | No |
| `EFS_META_REAP_KEY_MAX` | 31 bytes | `include/efs/meta_apply.h:1522` | `src/meta/meta_apply/sweep.c:371`, `src/server/raft_host.c:2866` | Reap collection returns EFS_ERR_PROTO on oversized key. | No |
| `EFS_META_SWEEP_BATCH_MAX` | 8 items | `include/efs/meta_apply.h:1511` | `src/server/raft_host.c:2808`, `src/server/raft_host.c:2835` | Log apply rejects oversized batches. | No |
| `EFS_META_SYMLINK_MAX` | 4095 bytes | `include/efs/meta_apply.h:692` | `src/kv/kv_snap.c:64`, `src/server/raft_host.c:2158` | Metadata symlink command decode rejects oversized targets. | No |
| `EFS_MIN_CHUNK_SIZE` | 128 KiB | `include/efs/common.h:28` | `src/common/common.c:10`, `src/data/erasure.c:147` | Chunk geometry validation rejects smaller powers of two. | Yes, chunk size within bounds |
| `EFS_MSG_MAX_LEN` | 3 GiB including type byte | `include/efs/protocol.h:25` | `src/wire/wire.c:8`, `src/wire/wire.c:17` | Wire pack and parse return EFS_ERR_PROTO for oversized frames. | No |
| `EFS_OPID_VAL_MAX` | 512 bytes | `include/efs/opid.h:82` | `src/meta/append_plan.c:190`, `src/meta/append_plan.c:506` | Append plan validation returns EFS_ERR_INVAL for oversized value. | No |
| `EFS_PACK_INDEX_MAX` | 512 entries | `include/efs/pack_mapping.h:234` | `src/server/raft_host.c:2915`, `src/server/packer.c:1587` | Packer flushes full batches and log dispatch returns EFS_ERR_UNSUPPORTED for oversized batches. | No |
| `EFS_PACK_LEDGER_MAX_BYTES` | 19,136 bytes | `include/efs/pack_ledger.h:31` | `src/common/pack_ledger.c:100` | Ledger decoder returns EFS_ERR_PROTO above cap. | No |
| `EFS_PACK_MAPPING_OBJECT_MAX` | 64 objects | `include/efs/pack_mapping.h:24` | `src/meta/pack_mapping.c:236`, `src/meta/pack_mapping.c:219` | Collector returns EFS_ERR_BUSY when full. | No |
| `EFS_PACK_MAX_PAYLOAD` | 16 KiB per record | `include/efs/packed_segment.h:17` | `src/common/packed_segment.c:57`, `src/common/packed_segment.c:180` | Encoder returns EFS_ERR_INVAL and packed-read parser returns EFS_ERR_PROTO above cap. | Yes, lower packing eligibility setting can apply |
| `EFS_PACK_MAX_RECORDS` | 512 records per segment | `include/efs/packed_segment.h:16` | `src/server/packer.c:455`, `src/server/packer.c:1439` | Packer starts another segment or skips a compact candidate. | No |
| `EFS_PACK_OBJECT_MAX_BYTES` | 19,296 bytes | `include/efs/pack_mapping.h:27` | `src/server/packer.c:1039`, `src/meta/meta_apply/pack.c:117` | Sizes the object encoding buffer and bounds object records. | No |
| `EFS_PACK_RETIRE_MAX` | 256 objects | `include/efs/pack_mapping.h:121` | `src/server/raft_host.c:2934`, `src/meta/meta_apply/pack.c:302` | Log dispatch returns EFS_ERR_UNSUPPORTED for oversized batches and direct apply returns EFS_ERR_INVAL. | No |
| `EFS_PACK_SWITCH_MAX` | 128 members | `include/efs/pack_mapping.h:98` | `src/meta/pack_mapping.c:307`, `src/meta/pack_mapping.c:328` | Packing switches split into batches and encoder returns EFS_ERR_INVAL above limit. | No |
| `EFS_PACK_UNINDEX_MAX` | 512 entries | `include/efs/pack_mapping.h:194` | `src/server/raft_host.c:2924`, `src/meta/meta_apply/pack.c:445` | Log dispatch returns EFS_ERR_UNSUPPORTED for oversized batches and direct apply returns EFS_ERR_INVAL. | No |
| `EFS_PACK_V1_MAX_PAYLOAD` | 4096 bytes per record | `include/efs/packed_segment.h:11` | `src/common/packed_segment.c:112` | Legacy image parser rejects longer payload. | No |
| `EFS_PENDING_CREATES_MAX` | 128 creates | `src/client/efs_fuse/open.c:971` | `src/client/efs_fuse/open.c:1008`, `src/client/efs_fuse/open.c:1027` | Waits for a slot up to the deadline, then new creates receive EIO. | No |
| `EFS_PUB_STAGE_RESOLVE_MAX` | 64 entries | `include/efs/meta_apply.h:1188` | `src/server/raft_host.c:31875`, `src/meta/meta_apply/pub_stage.c:722` | Resolve collector marks overflow and planner limits each lane. | No |
| `EFS_PUB_UNIT_MAX` | 64 chunks per unit | `include/efs/protocol.h:1785` | `src/server/raft_host.c:31904`, `src/client/ops.c:930` | Publication rejects oversized units with EFS_ERR_INVAL. | No |
| `EFS_PUT_ORPHAN_BATCH_MAX` | 32 records or tickets | `include/efs/put_orphan.h:27` | `src/server/raft_host.c:3051`, `src/server/raft_host.c:3070` | Invalid command counts return EFS_ERR_INVAL. | No |
| `EFS_PUT_ORPHAN_DELETE_MAX` | 32 items | `include/efs/protocol.h:395` | `src/server/raft_host.c:14873`, `src/server/put_orphan.c:73` | Invalid batch count returns EFS_ERR_INVAL. | No |
| `EFS_PUT_TICKET_BATCH_MAX` | 32 tickets per command | `include/efs/put_ticket.h:18` | `src/meta/put_ticket.c:806`, `src/server/status_batch.h:44` | Batch validation returns EFS_ERR_INVAL above limit. | No |
| `EFS_PUT_TICKET_DRAIN_MAX` | 64 tickets per apply | `include/efs/put_ticket.h:112` | `src/meta/put_ticket.c:747`, `src/server/raft_host.c:3143` | Rejects a larger drain with EFS_ERR_INVAL. | Yes, caller can request smaller drain |
| `EFS_PUT_TICKET_MAX` | 4096 live tickets per stream | `include/efs/put_ticket.h:16` | `src/meta/put_ticket.c:346`, `src/client/put_ticket_owner.c:339` | Member admission returns EFS_ERR_BUSY when full. | No |
| `EFS_PUT_TICKET_SETTLE_MAX` | 32 tickets per command | `include/efs/put_ticket.h:17` | `src/meta/put_ticket.c:774`, `src/client/put_ticket_owner.c:943` | Encoder/decoder path rejects oversized settle with EFS_ERR_INVAL. | No |
| `EFS_QUERY_MAX_OUTPUT` | 16 MiB | `include/efs/protocol.h:1232` | `src/server/raft_host.c:16254`, `src/server/raft_host.c:16303` | Invalid requested output bound returns EFS_ERR_INVAL. | Yes, request selects a lower bound |
| `EFS_QUERY_MAX_VISITS` | 1,000,000 visits | `include/efs/protocol.h:1233` | `src/server/raft_host.c:16255`, `src/client/efs_fuse/support.c:183` | Invalid requested visit budget returns EFS_ERR_INVAL. | Yes, request selects a lower budget |
| `EFS_QUERY_REFRESH_MAX_MS` | 3,600,000 ms | `src/server/query_refresh.h:89` | `src/server/query_refresh.h:100`, `src/server/raft_host.c:15653` | Refresh interval validation returns EFS_ERR_INVAL above this value. | Yes, interval within range |
| `EFS_RAFT_AE_MAX` | 128 entries per AppendEntries | `include/efs/raft.h:107` | `src/wire/wire.c:140`, `src/wire/wire.c:219` | Wire encoding and decoding return EFS_ERR_PROTO above maximum. | No |
| `EFS_RAFT_HOST_MAX_GROUPS` | 4 groups | `include/efs/protocol.h:781` | `src/mgmt/efs_mgmt.c:123`, `src/mgmt/efs_mgmt.c:124` | Caps the Raft host status reply and status reader. | No |
| `EFS_RAFT_MAX_PEERS` | 16 peer slots | `include/efs/raft.h:25` | `src/server/raft_host.c:1237`, `src/server/raft_host.c:1803` | Alias for EFS_MAX_NODES, filters out-of-range peer IDs. | No |
| `EFS_RAFT_RECV_MAX` | 16 messages per receive batch | `include/efs/raft.h:279` | `src/server/raft_host.c:9428`, `src/server/raft_host.c:9433` | Full batch is delivered and the next message begins a fresh batch. | No |
| `EFS_RDMA_INLINE_MAX` | 256 bytes | `include/efs/rdma.h:26` | `src/common/rdma.c:1118` | QP requests the cap and larger sends use a non-inline path. | Effective cap can be lower on device |
| `EFS_RDMA_MAX_CONNS` | 4096 registered connections | `src/common/rdma.c:232` | `src/common/rdma.c:849`, `src/common/rdma.c:234` | Registry overflow prevents another registration. | No |
| `EFS_READDIR_MAX` | 256 entries per reply | `include/efs/protocol.h:1506` | `src/server/raft_host.c:35002`, `src/client/inode_rpc.c:2429` | Server clamps the request and the decoder rejects oversized replies. | Yes, smaller requested page |
| `EFS_READDIR_REPLY_MAX_BYTES` | 72 KiB | `include/efs/protocol.h:1507` | `include/efs/protocol.h:1526`, `include/efs/protocol.h:1538` | Reply validator rejects longer frames. | No |
| `EFS_READDIR_SCAN_MAX` | 32,768 scan visits | `include/efs/protocol.h:1508` | `src/server/raft_host.c:34984` | Bounds combined raw scan work of the request. | No |
| `EFS_RECOVERY_CURSOR_MAX` | 64 bytes | `include/efs/protocol.h:371` | `src/server/raft_host.c:19829`, `src/server/raft_host.c:19858` | Recovery scan returns EFS_ERR_PROTO for an oversize key. | No |
| `EFS_REPORT_REPAIR_MAX` | 8 inode IDs | `src/client/write.c:1629` | `src/client/write.c:3616`, `src/client/write.c:3882` | Defers repairs beyond this pass's tracking capacity. | No |
| `EFS_RMSG_LOGICAL_MAX` | 128 MiB | `include/efs/rdma_message.h:17` | `src/common/rdma.c:1207`, `src/common/rdma_message.c:13` | Negotiation rejects larger advertisements and bounds logical frame size. | Yes, lower negotiated size |
| `EFS_RMSG_QUEUE_MAX` | 4 outstanding messages | `include/efs/rdma_message.h:13` | `src/common/rdma_message.c:137`, `src/common/rdma.c:1208` | Negotiation rejects larger advertisements and sender waits for room. | Yes, lower negotiated credit |
| `EFS_SEGMENT_AUDIT_MAX` | 256 entries | `include/efs/protocol.h:556` | `src/common/record_decode.c:98`, `src/server/segment_rebuild.c:169` | Audit scans one bounded page and reply decoder rejects oversized counts. | No |
| `EFS_SEGMENT_MAX_SIZE` | 128 KiB | `include/efs/erasure.h:38` | `src/server/packer.c:1356`, `src/common/packed_segment.c:9` | Geometry validation rejects larger packed segments. | No |
| `EFS_SERVER_MAX_CONNS` | 4096 connections | `src/server/server_internal.h:17` | `src/server/efsd.c:2106`, `src/server/efsd.c:2151` | Accept loop closes excess accepted sockets. | No |
| `EFS_SESSION_CLEANUP_KEY_MAX` | 65 bytes | `include/efs/session.h:26` | `include/efs/session.h:27–30` | Sizes each cleanup key slot. | No |
| `EFS_SESSION_CLEANUP_MAX` | 8 records | `include/efs/session.h:25` | `src/meta/session.c:1023`, `src/meta/session.c:1040` | Cleanup scanner stops at page size. | No |
| `EFS_SESSION_REVOKE_PARALLEL_MAX` | 32 workers | `include/efs/session_revoke.h:18` | `src/common/session_revoke.c:369`, `src/common/session_revoke.c:366` | Clamps revocation worker count to limit and available work. | Yes, lower requested parallelism |
| `EFS_SHUTDOWN_LIMIT_MS` | 55,000 ms | `src/server/efsd.c:325` | `src/server/efsd.c:327`, `src/server/efsd.c:607` | Bounds total shutdown work, reducing remaining drain time as elapsed time increases. | No |
| `EFS_SUM_SIZE` | 8 bytes | `include/efs/common.h:73` | `src/bench/bench_local.c:459`, `src/server/raft_host.c:14325` | Fixed fragment checksum field used by the record codec. | No |
| `EFS_TXN_BASE_VALUE_MAX` | 792 bytes | `include/efs/txn.h:34` | `src/kv/kv_snap.c:61`, `src/meta/txn.c:407` | Sizes space for a complete fence history and ordinary transaction values. | No |
| `EFS_TXN_DECISION_LIVE_MAX` | 578 bytes | `include/efs/txn.h:358` | `src/meta/txn.c:1503`, `src/meta/txn.c:1572` | Sizes live-decision row workspace. | No |
| `EFS_TXN_MAX_PART` | 144 participants | `include/efs/txn.h:24` | `src/kv/kv_snap.c:36`, `src/meta/session.c:602` | Participant validation rejects excess before encoding or applying. | No |
| `EFS_TXN_MAX_PENDING` | 16 pending rows | `include/efs/txn.h:470` | `src/meta/txn.c:1975`, `include/efs/txn.h:478` | Collector stops at the page bound. | No |
| `EFS_TXN_NAMESPACE_MAX_PART` | 144 participants | `include/efs/txn.h:32` | `src/meta/txn.c:55` | Namespace alias for EFS_TXN_MAX_PART. | No |
| `EFS_TXN_PREPARE_MAX` | 9120 bytes | `include/efs/txn.h:39` | `src/server/raft_host.c:23827`, `src/server/raft_host.c:23566` | Sizes the prepare encoding workspace. | No |
| `EFS_TXN_RECORD_MAX` | 4702 bytes | `include/efs/txn.h:37` | `src/meta/txn.c:18`, `src/server/raft_host.c:4243` | Sizes record buffers and bounds record reads. | No |
| `EFS_TXN_RED_COLLECT_MAX` | 1 MiB | `include/efs/txn.h:139` | `src/meta/txn.c:2043`, `src/meta/txn.c:2138` | Bounds redirect collection and refuses an oversized read. | No |
| `EFS_TXN_VALUE_MAX` | 4095 bytes | `include/efs/txn.h:36` | `src/kv/kv_snap.c:42`, `src/meta/txn.c:341` | Transaction encode and apply reject oversize values. | No |
| `EFS_WALK_MAX_COMPS` | 2048 components | `src/client/ops.c:1605` | `src/client/ops.c:1686–1687` | Path walker returns EFS_ERR_INVAL when a further component would exceed the array. | No |
| `EFS_WB_WORKERS_MAX` | 16 workers | `src/client/efs_fuse/writeback.c:14` | `src/client/efs_fuse/writeback.c:426`, `src/client/efs_fuse/writeback.c:57` | Writeback startup clamps the requested worker count. | Yes, worker count within ceiling |
| `EFS_WIRE_RAFT_MAX_CMD` | 4 MiB | `include/efs/wire.h:58` | `src/wire/wire.c:145`, `src/wire/wire.c:234` | Wire codec returns EFS_ERR_PROTO above size limit. | No |
| `EFS_WRITER_QUEUE_CAP` | 1024 jobs | `src/server/writer.c:11` | `src/server/writer.c:57` | Bounds each writer queue and its admission credits. | No |
| `EFS_XATTR_BLOB_MAX` | 16 KiB | `include/efs/meta_cmd.h:371` | `src/client/inode_rpc.c:5241`, `src/meta/meta_apply/xattr.c:19` | Oversized reply or stored blob fails protocol validation. | No |
| `EFS_XATTR_NAME_MAX` | 255 bytes | `include/efs/meta_cmd.h:369` | `src/server/raft_host.c:2521`, `src/server/raft_host.c:28670` | Apply rejects oversized names with EFS_ERR_UNSUPPORTED. | No |
| `EFS_XATTR_VALUE_MAX` | 4096 bytes | `include/efs/meta_cmd.h:370` | `src/server/raft_host.c:2521`, `src/server/raft_host.c:28670` | Apply rejects oversized values with EFS_ERR_UNSUPPORTED. | No |
| `FRAG_LOC_CACHE_SIZE` | 65,536 slots | `src/server/store.c:3005` | `src/server/store.c:3027`, `src/server/store.c:3015` | Direct-mapped cache replaces entries on collision. | No |
| `GC_ACK_MAX` | 128 items | `src/server/raft_host.c:11264` | `src/server/raft_host.c:12740`, `src/server/raft_host.c:13040` | Batches acknowledgments and leaves subsequent work pending. | No |
| `GC_SCAN_MAX` | 256 records | `src/server/raft_host.c:11261` | `src/server/raft_host.c:11300`, `src/server/raft_host.c:11277` | Stops the garbage collection scan for this pass. | No |
| `GC_WM_ANCHOR_MAX` | 2 anchor IDs | `src/meta/meta_apply/gc.c:66` | `src/meta/meta_apply/gc.c:79`, `src/meta/meta_apply/gc.c:113` | Updates outside 1–2 return without changing watermark state. | No |
| `HOST_APPLIED_MAX_TAIL` | 1024 indexes | `src/server/raft_host.c:9469` | `src/server/raft_host.c:9537`, `src/server/raft_host.c:9544` | Triggers applied-index persistence and participates in bounded-wait determination. | No |
| `HOST_APPLY_WAIT_CAP_US` | 2,000,000 µs | `src/server/raft_host.c:116` | `src/server/raft_host.c:28844`, `src/server/raft_host.c:6745` | Caps the normal apply wait and allows timeout handling. | No |
| `HOST_CMD_COHORT_CMD_MAX` | 2560 bytes | `src/server/raft_host.c:22845` | `src/server/raft_host.c:22852`, `src/server/raft_host.c:23624` | Sizes per-command cohort storage and bounds cohort assembly. | No |
| `HOST_CMD_COHORT_MAX` | 8 commands | `src/server/raft_host.c:22844` | `src/server/raft_host.c:22944`, `src/server/raft_host.c:22853` | Closes a full cohort before adding a command. | No |
| `HOST_CMD_MAX` | 512 bytes | `src/server/raft_host.c:118` | `src/server/raft_host.c:6033`, `src/server/raft_host.c:8277` | Larger commands use allocation on the send path. | No |
| `HOST_COHORT_ORDINARY_VALUE_MAX` | 792 bytes | `src/server/raft_host.c:23692` | `src/server/raft_host.c:23694` | Compile-time assertion bounds two ordinary values in one cohort command. | No |
| `HOST_DECIDE_MAX` | 599 bytes | `src/server/raft_host.c:8669` | `src/server/raft_host.c:12067`, `src/server/raft_host.c:12118` | Sizes the decision command encoding buffer. | No |
| `HOST_FENCE_MAX_INFLIGHT` | 32 requests per slot | `src/server/raft_host.c:18043` | `src/server/raft_host.c:18049`, `src/server/raft_host.c:18106` | Fence slot acquisition declines when full. | No |
| `HOST_FIN_MAX` | 1024 items | `src/server/raft_host.c:243` | `src/server/raft_host.c:11873`, `src/server/raft_host.c:11878` | Full finish queue declines the insertion. | No |
| `HOST_FIN_MAX_NS` | 10,000,000,000 ns | `src/server/raft_host.c:11857` | `src/server/raft_host.c:12073`, `src/server/raft_host.c:12099` | Age threshold for abandoning or handing off deferred finalization. | No |
| `HOST_FRAME_MAX` | 4 MiB + 92 bytes | `src/server/raft_host.c:93` | `src/server/raft_host.c:16844–16850` | Returns EFS_ERR_INVAL for a larger frame at ingress. | No |
| `HOST_INBOX_MAX` | 256 frames | `src/server/raft_host.c:87` | `src/server/raft_host.c:16869–16890` | Full inbox returns EFS_ERR_BUSY. | No |
| `HOST_INBOX_SLICE_MAX` | 32 frames | `src/server/raft_host.c:90` | `src/server/raft_host.c:9286` | Drains up to one slice, leaving the rest queued. | No |
| `HOST_OUTBOX_MAX` | 2048 frames per peer | `src/server/raft_host.c:104` | `src/server/raft_host.c:1768`, `src/server/raft_host.c:1875` | Stops enqueueing when full. | No |
| `HOST_PROGRESS_WAIT_CAP_US` | 30,000,000 µs | `src/server/raft_host.c:6718` | `src/server/raft_host.c:6745` | Caps progress-only waits. | No |
| `HOST_PUB_SET_MAX` | 512 chunk indexes | `src/server/raft_host.c:31835` | `src/server/raft_host.c:31838`, `src/server/raft_host.c:31855` | Limits per-round publication resolution collection. | No |
| `HOST_REC_MAX` | 32 transactions per shard per pass | `src/server/raft_host.c:12299` | `src/server/raft_host.c:12578`, `src/server/raft_host.c:30656` | Caps a recovery scan page. | No |
| `HOST_SENDER_PIPE_MAX` | 8 frames | `src/server/raft_host.c:1278` | `src/server/raft_host.c:1282`, `src/server/raft_host.c:1412` | Caps sender pipeline depth. | Negotiated RDMA capacity can lower depth |
| `HOST_SPREAD_MAX` | 8 directories per GC tick | `src/server/raft_host.c:162` | `src/server/raft_host.c:25274` | Leaves subsequent directory spread jobs for a later tick. | No |
| `IMP_REC_MAX` | 16,842,761 bytes | `src/kv/kv_snap.c:492` | Definition only | Snapshot import receive buffer. Oversize record fails import. | No |
| `IP_DEV_MAX` | 8 entries | `src/common/rdma.c:441` | `src/common/rdma.c:471`, `src/common/rdma.c:445` | Additional IP-device associations are left out. | No |
| `KEY_MAX` | 320 bytes | `src/meta/txn.c:19` | `src/meta/txn.c:611`, `src/meta/txn.c:1753` | Alias for EFS_KV_KEY_MAX. | No |
| `KV_BLOCK_HASH_BYTES_MAX` | 16 KiB | `src/kv/kv_seg.c:42` | `src/kv/kv_seg.c:793` | Blocks above the hash budget use lookup without a block hash. | No |
| `KV_CANDIDATE_BYTES_MAX` | 4 MiB | `src/kv/kv_candidates.h:6` | `src/kv/kv_candidates.h:18` | Candidate bitmap allocation is skipped if too large. | No |
| `KV_FLUSH_FINISH_MAX` | 16 flush jobs | `src/kv/kv_compact.c:90` | `src/kv/kv_compact.c:166`, `src/kv/kv_compact.c:107` | Dispatches a batch and continues flushing. | No |
| `KV_LSM_KLEN_MAX` | 64 KiB | `src/kv/kv_lsm_internal.h:55` | `src/kv/kv_snap.c:611`, `src/kv/kv_seg.c:225` | Writer rejects invalid lengths and malformed stored keys fail decoding. | No |
| `KV_LSM_MAX_SEGS` | 64 segments | `src/kv/kv_lsm_internal.h:43` | `src/kv/kv_lsm_internal.h:46` | Sizes the scan stack threshold via KV_SCAN_STACK_SRCS. Larger scan workspaces use allocation. | No |
| `KV_LSM_PATH_MAX` | 1024 bytes including NUL | `src/kv/kv_lsm_internal.h:121` | `src/kv/kv_lsm.c:1649`, `src/kv/kv_wal.c:653` | KV open rejects a path of length 1024 or more. | No |
| `KV_LSM_RANGE_MAX` | 16 ranges | `src/kv/kv_lsm_internal.h:120` | Definition only | Declared range constant with no references found. | No |
| `KV_LSM_REC_MAX` | 256 MiB | `src/kv/kv_lsm_internal.h:59` | `src/kv/kv_wal.c:189`, `src/kv/kv_wal.c:514` | WAL write rejects oversize and replay treats the record as invalid. | No |
| `KV_LSM_SNAPSHOT_BLOCK_MAX` | 128 KiB | `src/kv/kv_lsm_internal.h:51` | `src/kv/kv_seg.c:1221`, `src/kv/kv_seg.c:1351` | Private block read returns EFS_ERR_BUSY above threshold. | No |
| `KV_LSM_VLEN_MAX` | 16 MiB | `src/kv/kv_lsm_internal.h:56` | `src/kv/kv_snap.c:611`, `src/kv/kv_seg.c:231` | Writer rejects oversized values and snapshot import rejects malformed records. | No |
| `KV_SEG_HASH_BYTES_MAX` | 128 KiB | `src/kv/kv_seg.c:43` | `src/kv/kv_seg.c:1110` | Exhausted segment hash budget leaves later blocks without a hash. | No |
| `LEDGER_MAX` | 65,536 live entries | `src/client/put_ticket_owner.c:20` | `src/client/put_ticket_owner.c:61`, `src/client/put_ticket_owner.c:277` | Admission waits for ledger room when full. | Build override via LEDGER_MAX |
| `LL_READ_BUF_MAX` | 16 MiB | `src/client/efs_fuse/ll_run.c:291` | `src/client/efs_fuse/ll_run.c:326`, `src/client/efs_fuse/ll_run.c:362` | Disables the reusable buffer and direct-reference path above threshold. | No |
| `LL_READ_REFS_MAX` | 32 references | `src/client/efs_fuse/ll_run.c:311` | `src/client/efs_fuse/ll_run.c:329`, `src/client/efs_fuse/ll_run.c:331` | Bounds zero-copy vector read, with buffered fallback when a vector cannot be built. | No |
| `LOST_MAX` | 64 inode IDs | `src/client/efs_fuse/write.c:57` | `src/client/efs_fuse/write.c:179`, `src/client/efs_fuse/write.c:58` | Exhaustion skips the additional inode's recovery attempt in this pass. | No |
| `MAX_OUTPUT` | 16 MiB | `src/client/commands/command.py:25` | `src/client/commands/command.py:179–181`, `src/client/commands/source.h:27` | Mounted query command raises ValueError if output exceeds the cap. | No |
| `MAX_TERM_BYTES` | 120 bytes | `src/client/commands/command.py:26` | `src/client/commands/command.py:43`, `src/client/commands/source.h:28` | Mounted query command rejects longer encoded search terms. | No |
| `META_WIN_MAX` | 256 chunk entries | `src/client/ops.c:1133` | `src/client/ops.c:1185`, `src/client/ops.c:1188` | Adaptive prefetch saturates at this size. | No |
| `MTIME_PIN_MAX` | 256 inode IDs | `src/client/write.c:1822` | `src/client/write.c:1837`, `src/client/write.c:1823` | Full pin table logs the condition and skips the new pin. | No |
| `OFF_MAX` | 2^(bits in off_t − 1) − 1 bytes | `src/client/efs_fuse/plock_init.h:32` | `src/client/efs_fuse/plock_init.c:166`, `src/client/efs_fuse/plock_init.c:169` | Lock endpoint calculation saturates for EOF and overflow. | No |
| `OPID_PEND_MAX` | 65 entries | `src/meta/txn.c:868` | `src/meta/txn.c:1116`, `src/meta/txn.c:871` | Collection stops at the pending entry cap. | No |
| `PK_COMPACT_MAX` | 64 candidates | `src/server/packer.c:1190` | `src/server/packer.c:1271`, `src/server/packer.c:1234` | Keeps the strongest candidates by replacing the weakest. | No |
| `PK_COUNT_NS` | 30,000,000,000 ns | `src/server/packer.c:393` | `src/server/packer.c:1850`, `src/server/packer.c:1855` | Refreshes cached counts after this interval. | No |
| `PK_SCAN_MAX` | 4096 candidate files per pass | `src/server/packer.c:77` | `src/server/packer.c:1997`, `src/server/packer.c:79` | Clips token-derived file intake to the compiled ceiling. | Yes, rate controls intake below the ceiling |
| `PK_SEGMENTS_MAX` | 32 segments per pass | `src/server/packer.c:1604` | `src/server/packer.c:1903`, `src/server/packer.c:1810` | Ends pack job collection at the smaller of the setting and compiled cap. | Yes, segments per pass within ceiling |
| `PUB_STAGE_VAL_MAX` | 767 bytes | `src/meta/meta_apply/pub_stage.c:12` | `src/meta/meta_apply/pub_stage.c:167`, `src/meta/meta_apply/pub_stage.c:223` | Sizes publication stage row buffers used in KV reads. | No |
| `PUT_SYNC_BACKOFF_MAX_NS` | 2,000,000,000 ns | `src/server/store.c:1694` | `src/server/store.c:1893` | Further retries stay at the capped delay. | No |
| `RAFT_CMD_MAX` | 8 MiB | `src/raft/raft_disk_internal.h:52` | `src/raft/raft_log.c:40`, `src/raft/raft_log.c:75` | Disk append rejects oversize and log decoder returns EFS_ERR_PROTO. | No |
| `RAFT_DISK_MAX_GROUPS` | 256 groups | `src/raft/raft_disk_internal.h:117` | `src/raft/raft_log.c:395`, `src/raft/raft_disk.c:656` | Disk APIs reject IDs outside 0–255. | No |
| `RAFT_DISK_PATH_MAX` | 1024 bytes including NUL | `src/raft/raft_disk_internal.h:55` | `src/raft/raft_disk.c:701`, `src/raft/raft_log.c:813` | Disk open rejects paths of length 1024 or more. | No |
| `RAFT_REC_MAX` | 8 MiB + 64 bytes | `src/raft/raft_disk_internal.h:53` | `src/raft/raft_log.c:116`, `src/raft/raft_log.c:507` | Oversized log records fail encoding or decode. | No |
| `RAW_RECORD_MAX` | 16,704 bytes | `src/meta/query_disk.c:48` | `src/meta/query_disk.c:1226`, `src/meta/query_disk.c:1775` | Used in query working-memory accounting. | No |
| `RD_LIMIT` | 16,384 diagnostic slots | `src/server/raft_host.c:642` | `src/server/raft_host.c:765`, `src/server/raft_host.c:723` | When no slot is available, skips diagnostic recording. | No |
| `REAP_SCAN_MAX` | 512 records | `src/server/raft_host.c:11262` | `src/server/raft_host.c:11343`, `src/server/raft_host.c:11329` | Stops collecting reap markers for this pass. | No |
| `REPORT_UNIT_RECORDS_MAX` | 768 records | `src/client/write.c:11489` | `src/client/write.c:11558` | Stops before a subsequent whole publication unit would exceed the target. | No |
| `RJ_CAP` | 262,144 records per member | `src/server/reclaim.c:68` | `src/server/reclaim.c:395`, `src/server/reclaim.c:567` | Reclaim journal returns EFS_ERR_BUSY when capacity is exceeded. | No |
| `SCAN_MAX` | 64 lock rows | `src/meta/lock.c:9` | `src/meta/lock.c:82`, `src/meta/lock.c:252` | Bounds record collection and derived batch workspace. | No |
| `SIZE_OWED_BUCKETS` | 256 buckets | `src/client/write.c:2751` | `src/client/write.c:2752`, `src/client/write.c:2760` | Sizes the size-update debt hash table. | No |
| `SPREAD_QMAX` | 256 directory IDs | `src/meta/dir_spread.c:5` | `src/meta/dir_spread.c:24`, `src/meta/dir_spread.c:7` | Full maintenance queue skips new work. | No |
| `SR_MARKS_MAX` | 256 markers | `src/server/segment_rebuild.c:66` | `src/server/segment_rebuild.c:635`, `src/server/segment_rebuild.c:627` | Collector marks page full and stops. | No |
| `STRIPE_CAP` | 262,144 records | `src/client/data_commit.c:54` | `src/client/data_commit.c:152`, `src/client/data_commit.c:53` | Table growth clamps to cap and admission triggers a sweep when full. | Build override via STRIPE_CAP |
| `SWEEP_CHANGE_MAX` | 64 changed rows | `src/meta/meta_apply/tsweep.c:13` | `src/meta/meta_apply/tsweep.c:154`, `src/meta/meta_apply/tsweep.c:14` | Stops apply for this sweep batch. | No |
| `SWEEP_SCAN_MAX` | 256 rows | `src/meta/meta_apply/tsweep.c:12` | `src/meta/meta_apply/tsweep.c:37`, `src/meta/meta_apply/tsweep.c:14` | Signals more scan work and stops this page. | No |
| `VALUE_MAX` | 16 KiB | `src/meta/query_disk.c:47` | `src/meta/query_disk.c:455`, `src/meta/query_disk.c:527` | Raw query export returns EFS_ERR_OVERFLOW for a larger value. | No |
| `VAL_MAX` | 4702 bytes | `src/meta/txn.c:18` | `src/meta/txn.c:611`, `src/meta/txn.c:2275` | Alias for EFS_TXN_RECORD_MAX. | No |
| `ZC_MAX_REGIONS` | 128 regions | `src/common/rdma.c:196` | `src/common/rdma.c:212`, `src/common/rdma.c:203` | Refuses additional zero-copy region registration. | No |
