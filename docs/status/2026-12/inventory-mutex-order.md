# Client pthread lock inventory

Source snapshot `f86db27ba9b66eef43efcb406d64ad1793f29c61`. The declaration inventory covers C sources and headers under `src/client/`, including the FUSE client and benchmark. Striped arrays have one declaration row. An unqualified `mu` is identified by its owning object or function. Where the source has no guard comment, the table labels nearby commentary or gives a short description inferred from the accesses.

## 1. Declarations

| Lock | Declaration | What the source comment says it guards |
| --- | --- | --- |
| `g_client.lock` | [`src/client/client_internal.h:142`](../../../src/client/client_internal.h) | Rare table lock for reallocation and snapshots (144). |
| `g_client.dir_lock[]` | [`src/client/client_internal.h:150`](../../../src/client/client_internal.h) | Per-parent-directory stripes let mutations in different directories overlap (143). |
| `g_client.dirty_mu` | [`src/client/client_internal.h:151`](../../../src/client/client_internal.h) | Dirty-set growth and dirty-operations counter. |
| `g_client.idx_mu` | [`src/client/client_internal.h:152`](../../../src/client/client_internal.h) | Inode, name and chunk index mutations. |
| `g_client.conn_lock[]` | [`src/client/client_internal.h:203`](../../../src/client/client_internal.h) | Nearby comment describes the per-node connection pool, busy slots and checkout generation (196–202). |
| `g_client.meta_flush_mu` | [`src/client/client_internal.h:254`](../../../src/client/client_internal.h) | Nearby comment describes the REPORT flush queue and background worker pool (249–251). |
| `g_bp_mu` | [`src/client/bufpool.c:27`](../../../src/client/bufpool.c) | Borrowed buffer credit is spent under this mutex (31). |
| `fault_drain_mu` | [`src/client/bufpool.c:551`](../../../src/client/bufpool.c) | Fault-only recovery worker retains charged scratch (548–549). |
| `commit_mu` | [`src/client/data_commit.c:59`](../../../src/client/data_commit.c) | No guard comment at declaration (COMMIT acknowledgment and stripe tables). |
| `sweep_mu` | [`src/client/data_commit.c:69`](../../../src/client/data_commit.c) | One sweep at a time. PUTs that encounter a full table wait for it. |
| `commit_group.mu` | [`src/client/data_commit.c:286`](../../../src/client/data_commit.c) | No guard comment at declaration (group completion). |
| `data_gate.mu` | [`src/client/efs_bench.c:489`](../../../src/client/efs_bench.c) | No guard comment at declaration (benchmark start gate). |
| `g_append_mu[].mu` | [`src/client/efs_fuse/append.c:33`](../../../src/client/efs_fuse/append.c) | The bucket's mutex guards an append entry's share count (28). |
| `g_pressure.mu` | [`src/client/efs_fuse/append.c:386`](../../../src/client/efs_fuse/append.c) | Nearby comment describes one coalesced pressure wakeup and cancellation before shutdown joins (381–384). |
| `g_owed.mu` | [`src/client/efs_fuse/append.c:643`](../../../src/client/efs_fuse/append.c) | Nearby field comments describe owed abandon entries and work, retry and answer notifications. |
| `efs_file_delegation.transition` | [`src/client/efs_fuse/delegation.c:35`](../../../src/client/efs_fuse/delegation.c) | Serializes per-file transitions. A parked open waits for a release (36). |
| `delegation.c::mu` | [`src/client/efs_fuse/delegation.c:44`](../../../src/client/efs_fuse/delegation.c) | Field comments name it for transition release counts and close/release progress (36–38). |
| `g_find_res_mu` | [`src/client/efs_fuse/find_res.c:25`](../../../src/client/efs_fuse/find_res.c) | No guard comment at declaration (retained FIND results). |
| `g_find_work_mu` | [`src/client/efs_fuse/find_res.c:27`](../../../src/client/efs_fuse/find_res.c) | No guard comment at declaration (FIND worker count). |
| `k159_mu` | [`src/client/efs_fuse/lookup.c:52`](../../../src/client/efs_fuse/lookup.c) | No guard comment at declaration (K159 arming and pin state). |
| `statfs_refresh_usage::ref_mu` | [`src/client/efs_fuse/namespace.c:418`](../../../src/client/efs_fuse/namespace.c) | No guard comment at declaration (refresh timestamp). |
| `g_open_mu` | [`src/client/efs_fuse/open.c:63`](../../../src/client/efs_fuse/open.c) | Per-inode open-description counts and lease edges. Also guards the open-wait count (58–65). |
| `g_open_edge_mu[]` | [`src/client/efs_fuse/open.c:135`](../../../src/client/efs_fuse/open.c) | Per-inode serialization for changes to the retained OPEN and close edges (see 851 and following). |
| `g_pending_create_mu` | [`src/client/efs_fuse/open.c:973`](../../../src/client/efs_fuse/open.c) | Nearby field comments describe pending CREATE table-full logging and freed-slot notification. |
| `g_open_retry_mu` | [`src/client/efs_fuse/open.c:1223`](../../../src/client/efs_fuse/open.c) | Retry worker's timed wait can be interrupted by stop (1221–1222). |
| `efs_open_intr.mu` | [`src/client/efs_fuse/open.h:144`](../../../src/client/efs_fuse/open.h) | Blocking record-lock request identity and signal cancellation state (139–142). |
| `g_plock_mu` | [`src/client/efs_fuse/plock_init.c:22`](../../../src/client/efs_fuse/plock_init.c) | No guard comment at declaration (local POSIX lock list and sequence). |
| `g_feat_mu` | [`src/client/efs_fuse/support.c:231`](../../../src/client/efs_fuse/support.c) | Export feature mask and TTL cache, repolled without the client table lock (225–227). |
| `g_inval.mu` | [`src/client/efs_fuse/support.c:374`](../../../src/client/efs_fuse/support.c) | No guard comment at declaration (invalidation queue and worker state). |
| `g_virtual_open_mu` | [`src/client/efs_fuse/support.c:398`](../../../src/client/efs_fuse/support.c) | No guard comment at declaration (virtual open byte budget). |
| `g_vq_mu` | [`src/client/efs_fuse/support.c:544`](../../../src/client/efs_fuse/support.c) | No guard comment at declaration (virtual query entries and sequence). |
| `fuse_create_eio_note::mu` | [`src/client/efs_fuse/support.c:1231`](../../../src/client/efs_fuse/support.c) | Per-stage rate-limit windows so a LOOKUP storm cannot hide other stages (1230). |
| `g_wb.mu` | [`src/client/efs_fuse/writeback.c:46`](../../../src/client/efs_fuse/writeback.c) | Writeback queue state. Worker list and count are written only by the start path with shutdown clear (41–44). |
| `g_bounce.mu` | [`src/client/efs_fuse/writeback.c:106`](../../../src/client/efs_fuse/writeback.c) | No guard comment at declaration (bounce buffer pool). |
| `opid_mu` | [`src/client/inode_rpc.c:331`](../../../src/client/inode_rpc.c) | Nearby comment describes shared operation identities and the contiguous acknowledgment window (327–330). |
| `rpc_fault_xattr_reply::mu` | [`src/client/inode_rpc.c:1020`](../../../src/client/inode_rpc.c) | Fault-only marker consumption for the named xattr (1016). |
| `rpc_fault_create_reply::mu` | [`src/client/inode_rpc.c:1075`](../../../src/client/inode_rpc.c) | Fault-only staged CREATE replay and identity check (1068–1071). |
| `g_vic_mu` | [`src/client/inode_rpc.c:1718`](../../../src/client/inode_rpc.c) | Nearby comment describes cached validated inode information (1706–1714). |
| `session_start_mu` | [`src/client/inode_rpc.c:2909`](../../../src/client/inode_rpc.c) | Single session bootstrap per mount, with shared established latch and per-waiter deadlines (2906–2908). |
| `fault_count_take::mu` | [`src/client/inode_rpc.c:3065`](../../../src/client/inode_rpc.c) | Fault-marker count decremented on each forced refusal (3061–3062). |
| `append_reply_fault::mu` | [`src/client/inode_rpc.c:4158`](../../../src/client/inode_rpc.c) | Fault-only count of committed APPEND reservations whose replies are lost (4153–4155). |
| `parked_mu` | [`src/client/inode_rpc.c:5411`](../../../src/client/inode_rpc.c) | Tracks member NEXT requests that unmount must unpark (5409–5410). |
| `col_mu` | [`src/client/inode_rpc.c:5679`](../../../src/client/inode_rpc.c) | Nearby comment describes the receipt collector's acknowledgment-driven sweep and retry timer (5673–5678). |
| `efs_meta_read_routes.mu` | [`src/client/metadata_read_route.h:12`](../../../src/client/metadata_read_route.h) | Route hint table. Collisions or stale entries can add a validated RPC hop (7–9). |
| `efs_client_ensure_dir_locks::init_mu` | [`src/client/ops.c:40`](../../../src/client/ops.c) | No guard comment at declaration (one-time directory lock setup). |
| `g_epoch_mu[]` | [`src/client/ops.c:345`](../../../src/client/ops.c) | Content epoch slots, with leaf locks. A collision can evict a slot (340–342). |
| `map_fresh_mu[]` | [`src/client/ops.c:697`](../../../src/client/ops.c) | Nearby comment describes cached mapping freshness per inode and chunk (690–693). |
| `pull_fan.mu` | [`src/client/ops.c:1002`](../../../src/client/ops.c) | No guard comment at declaration (pull fan-out work and error state). |
| `efs_client_pull_layout_miss::mu` | [`src/client/ops.c:1134`](../../../src/client/ops.c) | Nearby comment describes adaptive metadata pull windows and read-ahead (1128–1132). |
| `state_mu` | [`src/client/progress.c:25`](../../../src/client/progress.c) | All progress records' steps, watches, sleepers and cancellation state. Documented leaf (23–24). |
| `stored_mu` | [`src/client/progress.c:512`](../../../src/client/progress.c) | Most recent data-store timestamps per inode in a direct-mapped table (508–510). |
| `efs_qlock.mu` | [`src/client/progress.h:395`](../../../src/client/progress.h) | Queued ownership and waiter progress (390–393). |
| `g_ledger.mu` | [`src/client/put_ticket_owner.c:46`](../../../src/client/put_ticket_owner.c) | Nearby field comments describe the ticket ledger, sequence ordering and waiters for slots (47–50). |
| `g_ledger.settle_mu` | [`src/client/put_ticket_owner.c:46`](../../../src/client/put_ticket_owner.c) | No separate declaration comment (settle-pass serialization). |
| `g_gen_mu` | [`src/client/put_ticket_owner.c:100`](../../../src/client/put_ticket_owner.c) | Inode to FileID generation cache (96–97). |
| `g_admit.mu` | [`src/client/put_ticket_owner.c:401`](../../../src/client/put_ticket_owner.c) | No guard comment at declaration (batched admission queues). |
| `g_settle.mu` | [`src/client/put_ticket_owner.c:999`](../../../src/client/put_ticket_owner.c) | Background settle worker state, separate from FUSE, REPORT and fsync callers (997). |
| `put_win_mu` | [`src/client/put_window.c:30`](../../../src/client/put_window.c) | Oldest-first PUT windows and their count. The waiters counter changes under this lock (27–32). |
| `get_batch.mu` | [`src/client/read.c:1048`](../../../src/client/read.c) | No guard comment at declaration (per-batch completion count). |
| `g_rdcache.mu[]` | [`src/client/read.c:1073`](../../../src/client/read.c) | Nearby entry comments describe reader pins that forbid eviction or overwrite (1069–1070). |
| `g_rdcache_init_mu` | [`src/client/read.c:1080`](../../../src/client/read.c) | No guard comment at declaration (read-cache initialization). |
| `g_get_sh[].mu` | [`src/client/read.c:1912`](../../../src/client/read.c) | Nearby comment describes sharded GET worker queues (1905–1909). |
| `g_get_init` | [`src/client/read.c:1924`](../../../src/client/read.c) | No guard comment at declaration (GET pool setup and shutdown). |
| `read_known_mu` | [`src/client/read.c:2469`](../../../src/client/read.c) | Nearby comment describes the last received content epoch, revision and size before a pull (2463–2466). |
| `rw_span.c::g_mu` | [`src/client/rw_span.c:9`](../../../src/client/rw_span.c) | Single mutex for the active reader and writer lists (11–13). |
| `g_lru_mu` | [`src/client/stage_evict.c:66`](../../../src/client/stage_evict.c) | Nearby field comments describe the staging LRU and its free list (63–70). |
| `g_evict_mu` | [`src/client/stage_evict.c:285`](../../../src/client/stage_evict.c) | No guard comment at declaration (staging evictor wake/stop state). |
| `g_opin_mu` | [`src/client/stage_evict.c:315`](../../../src/client/stage_evict.c) | Operation pin counts. Pin and unpin use a leaf lock (311–314). |
| `g_stop.gate` | [`src/client/stop_control.h:33`](../../../src/client/stop_control.h) | Rwlock. Mutation callbacks use shared admission. Exclusive admission excludes new callbacks and handoffs during stop (184–195, 236–237). |
| `g_stop.control_mu` | [`src/client/stop_control.h:37`](../../../src/client/stop_control.h) | No guard comment at declaration (stop command and detach serialization). |
| `g_stop.status_mu` | [`src/client/stop_control.h:50`](../../../src/client/stop_control.h) | Nearby comment describes the status file that outlives the control endpoint (45–49). |
| `efs_fault_write_hold::mu` | [`src/client/write.c:118`](../../../src/client/write.c) | Fault-only WRITE counting after the one-shot trigger (113–115). |
| `g_wb_error_mu` | [`src/client/write.c:189`](../../../src/client/write.c) | No guard comment at declaration (per-inode writeback error records). |
| `g_putid_mu` | [`src/client/write.c:582`](../../../src/client/write.c) | Nearby field comments describe live PUT identities and tombstones (580–581). |
| `replay_fan.mu` | [`src/client/write.c:2260`](../../../src/client/write.c) | Next replay claim and the wait that can end further claims (2259, 2264). |
| `g_size_owed_mu` | [`src/client/write.c:2754`](../../../src/client/write.c) | Owed-size hash chains and count, with an atomic count read for K273 (2752–2753). |
| `report_fault_hold::mu` | [`src/client/write.c:2976`](../../../src/client/write.c) | Fault-only REPORT delay and failure state (2971–2973). |
| `put_reply_fault::mu` | [`src/client/write.c:4887`](../../../src/client/write.c) | No guard comment at declaration (fault-only PUT reply collision state). |
| `g_put_full_mu` | [`src/client/write.c:4906`](../../../src/client/write.c) | Each member's latest full refusal and related counts (4904–4910). |
| `g_dgobj_mu` | [`src/client/write.c:5186`](../../../src/client/write.c) | No guard comment at declaration (delta-object hash table). |
| `put_batch.mu` | [`src/client/write.c:6574`](../../../src/client/write.c) | Per-submit batch tracker, live until its workers finish (6568–6572). |
| `g_dcache_pin_mu` | [`src/client/write.c:6900`](../../../src/client/write.c) | Per-inode pin keys and counts. Slot mutex precedes pin mutex (6890–6895). |
| `g_dcache.shard[]` | [`src/client/write.c:7120`](../../../src/client/write.c) | Slot indexes are owned by the slot's shard lock (7129–7130). |
| `g_dcache.shard_io[]` | [`src/client/write.c:7126`](../../../src/client/write.c) | Serializes the network base-read and PUT phase per shard (7121–7125). |
| `g_unit_mu` | [`src/client/write.c:485,11033`](../../../src/client/write.c) | Dead unit count and the REPORTs/writers waiting at a unit gate (11031–11035). Line 485 is the tentative declaration of the same object. |
| `g_reclaim.mu` | [`src/client/write.c:13015`](../../../src/client/write.c) | Nearby comment describes a background round-robin reclaim pool and low-water mark (13010–13012). |
| `g_put_sh[].mu` | [`src/client/write.c:13405`](../../../src/client/write.c) | Per-shard job queue, worker wakeup/shutdown and producer room line (13401–13408). |
| `g_put_init` | [`src/client/write.c:13481`](../../../src/client/write.c) | No guard comment at declaration (PUT pool setup and shutdown). |

## 2. Observed acquisition order

Each row gives one same-thread witness. Paths in this table are relative to `src/client/` unless they start with `src/`. The order is from a source read of the holding function and its immediate callees. I followed additional forwarding steps where shown for lock helpers, the synchronous FORCE callback and the registered FUSE eviction hooks. A successful trylock counts as an acquisition. A lock held across a condition wait is counted only where the thread owns it. A mutex released before the next lock is taken contributes no pair.

The table records observed class-level order. Directory stripes taken together use ascending indices. Worker creation, arbitrary callbacks, library internals and deeper RPC call chains were outside the traversal. Logical ownership such as the queued append lock's `held` flag is outside the pthread pairs. An opposite-order mark means both directions have source witnesses under the stated conditions.

| Held | Taken | Witness | Opposite order observed |
| --- | --- | --- | --- |
| `commit_group.mu` | `state_mu` | commit_one data_commit.c:368–373 → efs_cv_broadcast progress.c:214. | — |
| `delegation.c::mu` | `state_mu` | set_mode efs_fuse/delegation.c:214 → efs_cv_broadcast progress.c:214. | — |
| `efs_file_delegation.transition` | `delegation.c::mu` | open_step efs_fuse/delegation.c:1636–1644 (successful trylock). | — |
| `efs_qlock.mu` | `state_mu` | efs_qlock_unlock progress.c:1132 → efs_watch_drop progress.c:245. | — |
| `fault_drain_mu` | `g_bp_mu` | fault_drain_update bufpool.c:565 → efs_buf_free bufpool.c:709 (fault build). | — |
| `g_admit.mu` | `state_mu` | admit_batched put_ticket_owner.c:492 → efs_progress_merge progress.c:477. | — |
| `g_bp_mu` | `g_zc_lock` | buf_alloc bufpool.c:633 → efs_rdma_zc_region_add src/common/rdma.c:211 (RDMA build). | — |
| `g_bp_mu` | `state_mu` | efs_buf_pressure_end bufpool.c:192 → efs_cv_broadcast progress.c:214. | — |
| `g_client.dir_lock[]` | `g_client.dirty_mu` | evict_one stage_evict.c:487–489. | — |
| `g_client.dir_lock[]` | `g_client.idx_mu` | evict_one stage_evict.c:487–488. | — |
| `g_client.dir_lock[]` | `g_dcache.shard[]` | report_dirty_ino_run write.c:4146 → dcache_identity_abandon write.c:12236 (single-inode snapshot). | — |
| `g_client.dir_lock[]` | `g_dcache_pin_mu` | evict_one stage_evict.c:494 → efs_dcache_ino_pinned write.c:7101. | — |
| `g_client.dir_lock[]` | `g_lru_mu` | evict_one stage_evict.c:487–498. | — |
| `g_client.dir_lock[]` | `g_open_mu` | evict_one stage_evict.c:495 → efs_client_stage_is_open stage_evict.c:93 → efs_client_ino_is_open efs_fuse/open.c:1359 (FUSE pin hook). | — |
| `g_client.dir_lock[]` | `g_opin_mu` | evict_one stage_evict.c:495 → stage_op_pinned stage_evict.c:435. | — |
| `g_client.dir_lock[]` | `g_plock_mu` | evict_one stage_evict.c:496 → stage_ino_has_plock stage_evict.c:98 → efs_client_ino_has_plock efs_fuse/plock_init.c:153 (FUSE pin hook). | — |
| `g_client.dir_lock[]` | `g_putid_mu` | report_dirty_ino_run write.c:3771 → putid_drop write.c:812 (single-inode snapshot). | — |
| `g_client.dir_lock[]` | `g_rdcache.mu[]` | apply_chunk_recs ops.c:322 → efs_rdcache_invalidate read.c:1622. | — |
| `g_client.dir_lock[]` | `g_unit_mu` | report_dirty_ino_run write.c:3797 → report_units_shape write.c:11502 (single-inode snapshot). | — |
| `g_client.dir_lock[]` | `g_wb_error_mu` | report_dirty_ino_run write.c:4145 → wb_error_record_add write.c:287 (single-inode snapshot). | — |
| `g_client.dir_lock[]` | `report_fault_hold::mu` | report_dirty_ino_run write.c:3740 → report_fault_hold write.c:2985 (fault build and single-inode snapshot for all three outer locks). | — |
| `g_client.dir_lock[lower]` | `g_client.dir_lock[higher]` | efs_client_lock_dirs2 ops.c:146–151 → dir_lock_take ops.c:94. All-stripe acquisition also ascends at ops.c:174–175. | — |
| `g_client.dirty_mu` | `g_client.meta_flush_mu` | report_ask_failed write.c:1381 → meta_flush_queue write.c:4649. | — |
| `g_client.dirty_mu` | `g_dcache_pin_mu` | evict_one stage_evict.c:494 → efs_dcache_ino_pinned write.c:7101. | — |
| `g_client.dirty_mu` | `g_lru_mu` | evict_one stage_evict.c:487–498. | — |
| `g_client.dirty_mu` | `g_open_mu` | evict_one stage_evict.c:495 → efs_client_stage_is_open stage_evict.c:93 → efs_client_ino_is_open efs_fuse/open.c:1359 (FUSE pin hook). | — |
| `g_client.dirty_mu` | `g_opin_mu` | evict_one stage_evict.c:495 → stage_op_pinned stage_evict.c:435. | — |
| `g_client.dirty_mu` | `g_plock_mu` | evict_one stage_evict.c:496 → stage_ino_has_plock stage_evict.c:98 → efs_client_ino_has_plock efs_fuse/plock_init.c:153 (FUSE pin hook). | — |
| `g_client.dirty_mu` | `state_mu` | write_accept_end write.c:1618 → efs_cv_broadcast progress.c:214. | — |
| `g_client.idx_mu` | `g_client.dirty_mu` | evict_one stage_evict.c:487–489. | — |
| `g_client.idx_mu` | `g_dcache.shard[]` | report_dirty_ino_run write.c:4146 → dcache_identity_abandon write.c:12236 (single-inode snapshot). | — |
| `g_client.idx_mu` | `g_dcache_pin_mu` | evict_one stage_evict.c:494 → efs_dcache_ino_pinned write.c:7101. | — |
| `g_client.idx_mu` | `g_epoch_mu[]` | efs_client_epoch_sweep ops.c:551–553. | — |
| `g_client.idx_mu` | `g_lru_mu` | evict_one stage_evict.c:487–498. | — |
| `g_client.idx_mu` | `g_open_mu` | evict_one stage_evict.c:495 → efs_client_stage_is_open stage_evict.c:93 → efs_client_ino_is_open efs_fuse/open.c:1359 (FUSE pin hook). | — |
| `g_client.idx_mu` | `g_opin_mu` | evict_one stage_evict.c:495 → stage_op_pinned stage_evict.c:435. | — |
| `g_client.idx_mu` | `g_plock_mu` | evict_one stage_evict.c:496 → stage_ino_has_plock stage_evict.c:98 → efs_client_ino_has_plock efs_fuse/plock_init.c:153 (FUSE pin hook). | — |
| `g_client.idx_mu` | `g_putid_mu` | report_dirty_ino_run write.c:3771 → putid_drop write.c:812 (single-inode snapshot). | — |
| `g_client.idx_mu` | `g_rdcache.mu[]` | apply_chunk_recs ops.c:322 → efs_rdcache_invalidate read.c:1622. | — |
| `g_client.idx_mu` | `g_unit_mu` | report_dirty_ino_run write.c:3797 → report_units_shape write.c:11502 (single-inode snapshot). | — |
| `g_client.idx_mu` | `g_wb_error_mu` | report_dirty_ino_run write.c:4145 → wb_error_record_add write.c:287 (single-inode snapshot). | — |
| `g_client.idx_mu` | `report_fault_hold::mu` | report_dirty_ino_run write.c:3740 → report_fault_hold write.c:2985 (fault build and single-inode snapshot for all three outer locks). | — |
| `g_client.lock` | `g_client.dir_lock[]` | efs_client_table_lock ops.c:190–191 → efs_client_lock_all_dirs ops.c:174–175. | — |
| `g_client.lock` | `g_client.dirty_mu` | evict_one stage_evict.c:487–489. | — |
| `g_client.lock` | `g_client.idx_mu` | evict_one stage_evict.c:487–488. | — |
| `g_client.lock` | `g_dcache.shard[]` | report_dirty_ino_run write.c:4146 → dcache_identity_abandon write.c:12236 (single-inode snapshot). | — |
| `g_client.lock` | `g_dcache_pin_mu` | evict_one stage_evict.c:494 → efs_dcache_ino_pinned write.c:7101. | — |
| `g_client.lock` | `g_lru_mu` | evict_one stage_evict.c:487–498. | — |
| `g_client.lock` | `g_open_mu` | evict_one stage_evict.c:495 → efs_client_stage_is_open stage_evict.c:93 → efs_client_ino_is_open efs_fuse/open.c:1359 (FUSE pin hook). | — |
| `g_client.lock` | `g_opin_mu` | evict_one stage_evict.c:495 → stage_op_pinned stage_evict.c:435. | — |
| `g_client.lock` | `g_plock_mu` | evict_one stage_evict.c:496 → stage_ino_has_plock stage_evict.c:98 → efs_client_ino_has_plock efs_fuse/plock_init.c:153 (FUSE pin hook). | — |
| `g_client.lock` | `g_putid_mu` | report_dirty_ino_run write.c:3771 → putid_drop write.c:812 (single-inode snapshot). | — |
| `g_client.lock` | `g_unit_mu` | report_dirty_ino_run write.c:3797 → report_units_shape write.c:11502 (single-inode snapshot). | — |
| `g_client.lock` | `g_wb_error_mu` | report_dirty_ino_run write.c:4145 → wb_error_record_add write.c:287 (single-inode snapshot). | — |
| `g_client.lock` | `report_fault_hold::mu` | report_dirty_ino_run write.c:3740 → report_fault_hold write.c:2985 (fault build and single-inode snapshot for all three outer locks). | — |
| `g_dcache.shard[]` | `g_bp_mu` | efs_dcache_trim_metadata write.c:7660 → efs_buf_metadata_free bufpool.c:744. | — |
| `g_dcache.shard[]` | `g_client.meta_flush_mu` | dcache_flush_slot_inner_budgeted write.c:10165 → meta_flush_queue write.c:4649. | — |
| `g_dcache.shard[]` | `g_dcache_pin_mu` | efs_dcache_retire_clipped write.c:7922 → dcache_pin_release write.c:6968. | — |
| `g_dcache.shard[]` | `g_epoch_mu[]` | dcache_put_now_budgeted write.c:7435–7437 → efs_client_epoch_get ops.c:594. | — |
| `g_dcache.shard[]` | `g_wb_error_mu` | dcache_given_up_drop write.c:12212 → wb_error_record_resolve write.c:404. | — |
| `g_dcache.shard[]` | `opid_mu` | efs_dcache_publication_request_ticketed write.c:8221 → efs_client_publication_id inode_rpc.c:363. | — |
| `g_dcache.shard[]` | `put_win_mu` | dcache_steal_dirty_budgeted write.c:9527 → put_win_open put_window.c:73. | — |
| `g_dcache.shard_io[]` | `g_bp_mu` | dcache_steal_dirty_budgeted write.c:9529 → efs_buf_free bufpool.c:709. | — |
| `g_dcache.shard_io[]` | `g_client.dir_lock[]` | dcache_replay_stale_ex_budgeted write.c:12967 → dcache_put_now → dcache_put_now_budgeted write.c:7466 (PUT forwarding helper). | — |
| `g_dcache.shard_io[]` | `g_client.idx_mu` | dcache_replay_stale_ex_budgeted write.c:12848 → export_chunk_copy write.c:434. | — |
| `g_dcache.shard_io[]` | `g_client.meta_flush_mu` | dcache_flush_slot_inner_budgeted write.c:10165 → meta_flush_queue write.c:4649. | — |
| `g_dcache.shard_io[]` | `g_dcache.shard[]` | dcache_steal_dirty_budgeted write.c:9482–9483. | — |
| `g_dcache.shard_io[]` | `g_dcache_pin_mu` | dcache_flush_slot_inner_budgeted write.c:10215 → dcache_pin_add write.c:6947. | — |
| `g_dcache.shard_io[]` | `g_epoch_mu[]` | dcache_replay_stale_ex_budgeted write.c:12977 → efs_client_epoch_get ops.c:594. | — |
| `g_dcache.shard_io[]` | `g_putid_mu` | dcache_replay_stale_ex_budgeted write.c:12805 → replay_span_without_body write.c:12646. | — |
| `g_dcache.shard_io[]` | `g_rdcache.mu[]` | dcache_replay_stale_ex_budgeted write.c:12967 → dcache_put_now → dcache_put_now_budgeted write.c:7409 → efs_rdcache_invalidate read.c:1622 (PUT forwarding helper). | — |
| `g_dcache.shard_io[]` | `put_win_mu` | dcache_steal_dirty_budgeted write.c:9527 → put_win_open put_window.c:73. | — |
| `g_find_res_mu` | `g_virtual_open_mu` | find_res_open efs_fuse/find_res.c:197–200 → virtual_file_open efs_fuse/support.c:453. | — |
| `g_find_res_mu` | `g_vq_mu` | find_res_intern efs_fuse/find_res.c:182–185 → vq_intern efs_fuse/support.c:559. | — |
| `g_get_init` | `g_get_sh[].mu` | efs_client_read_pools_stop read.c:2024–2032. | — |
| `g_ledger.mu` | `commit_mu` | settle_forget put_ticket_owner.c:780 → efs_client_stripe_closed data_commit.c:279. | — |
| `g_ledger.mu` | `g_settle.mu` | ledger_add put_ticket_owner.c:279 → efs_client_put_settle_kick put_ticket_owner.c:1030. | — |
| `g_ledger.mu` | `opid_mu` | ledger_add put_ticket_owner.c:289 → efs_client_put_id inode_rpc.c:373. | — |
| `g_ledger.mu` | `state_mu` | efs_client_put_release put_ticket_owner.c:642 → efs_line_wake progress.c:856. | — |
| `g_ledger.settle_mu` | `g_ledger.mu` | efs_client_put_settle put_ticket_owner.c:983–990 → settle_pass put_ticket_owner.c:926 (successful trylock). | — |
| `g_open_edge_mu[]` | `delegation.c::mu` | efs_open_acquire_fileid_run efs_fuse/open.c:768,844 → efs_delegation_abandon efs_fuse/delegation.c:920. | — |
| `g_open_edge_mu[]` | `g_client.dir_lock[]` | efs_fuse_release_ino efs_fuse/release.c:52 → efs_client_stage_evict_ino stage_evict.c:823 → efs_client_table_lock ops.c:191. | — |
| `g_open_edge_mu[]` | `g_client.idx_mu` | efs_fuse_release_ino efs_fuse/release.c:52 → efs_client_stage_evict_ino stage_evict.c:824. | — |
| `g_open_edge_mu[]` | `g_client.lock` | efs_fuse_release_ino efs_fuse/release.c:52 → efs_client_stage_evict_ino stage_evict.c:823 → efs_client_table_lock ops.c:190. | — |
| `g_open_edge_mu[]` | `g_gen_mu` | efs_open_acquire_fileid_run efs_fuse/open.c:768,830 → efs_client_put_fileid_note put_ticket_owner.c:109. | — |
| `g_open_edge_mu[]` | `g_lru_mu` | efs_fuse_release_ino efs_fuse/release.c:52 → efs_client_stage_evict_ino stage_evict.c:831. | — |
| `g_open_edge_mu[]` | `g_open_mu` | efs_fuse_release_ino efs_fuse/release.c:21–29 → efs_open_flock_release_locked efs_fuse/open.c:357. | — |
| `g_open_edge_mu[]` | `g_virtual_open_mu` | efs_fuse_release_ino efs_fuse/release.c:33 → efs_file_close efs_fuse/support.c:437. | — |
| `g_open_mu` | `g_owed.mu` | efs_open_drain_pending efs_fuse/open.c:691–694 → append_abandon_owed efs_fuse/append.c:682. | — |
| `g_open_mu` | `state_mu` | efs_open_append_published_wait efs_fuse/open.c:1412 → efs_progress_merge progress.c:477. | — |
| `g_owed.mu` | `state_mu` | append_abandon_owed_wait efs_fuse/append.c:707–713 → efs_wait_cond progress.c:783 → wait_cond progress.c:724. | — |
| `g_plock_mu` | `efs_open_intr.mu` | plock_grant efs_fuse/plock_init.c:312 → efs_open_intr_fired efs_fuse/open.c:478. | — |
| `g_pressure.mu` | `state_mu` | fuse_pressure_main efs_fuse/append.c:425–428 → efs_wait_cancel progress.c:801. | — |
| `g_put_init` | `g_put_sh[].mu` | put_pool_ensure write.c:13505. | — |
| `g_put_init` | `state_mu` | put_pool_ensure write.c:13507 → efs_line_wake progress.c:856. | — |
| `g_put_sh[].mu` | `state_mu` | put_pool_thread write.c:13450 → efs_line_busy progress.c:879. | — |
| `g_rdcache.mu[]` | `g_bp_mu` | efs_rdcache_trim read.c:1124–1129 → efs_buf_free bufpool.c:709. | — |
| `g_stop.control_mu` | `g_client.dirty_mu` | efs_stop_prepare stop_control.h:248 → efs_control_drain efs_fuse/release.c:65 → efs_client_report_pressure_stats write.c:1676 (synchronous FORCE). | — |
| `g_stop.control_mu` | `g_dcache.shard[]` | efs_stop_prepare stop_control.h:248 → efs_control_drain efs_fuse/release.c:63 → efs_dcache_pending_records write.c:9968 (synchronous FORCE). | — |
| `g_stop.control_mu` | `g_stop.gate (write)` | efs_stop_server stop_control.h:340–350 → efs_stop_prepare stop_control.h:229 (successful try-write). | Yes |
| `g_stop.gate (read)` | `delegation.c::mu` | ll_open efs_fuse/main.c:341–346 → ll_open_run efs_fuse/ll_run.c:270 → efs_open_call_parked efs_fuse/delegation.c:1616 (pending-open handoff). | — |
| `g_stop.gate (write)` | `g_client.dirty_mu` | efs_stop_prepare stop_control.h:248 → efs_control_drain efs_fuse/release.c:65 → efs_client_report_pressure_stats write.c:1676 (synchronous FORCE). | — |
| `g_stop.gate (write)` | `g_dcache.shard[]` | efs_stop_prepare stop_control.h:248 → efs_control_drain efs_fuse/release.c:63 → efs_dcache_pending_records write.c:9968 (synchronous FORCE). | — |
| `g_stop.gate (write)` | `g_stop.control_mu` | efs_stop_server stop_control.h:340 on a subsequent command, after efs_stop_prepare retains write ownership at stop_control.h:264–266. | Yes |
| `g_unit_mu` | `g_bp_mu` | efs_client_unit_end write.c:11312 → efs_buf_pressure_progress bufpool.c:299. | — |
| `g_unit_mu` | `g_dcache.shard[]` | efs_dcache_discard_dirty write.c:10733. | — |
| `g_unit_mu` | `g_dcache_pin_mu` | efs_dcache_discard_dirty write.c:10752 → dcache_pin_release write.c:6968. | — |
| `g_unit_mu` | `g_epoch_mu[]` | efs_dcache_discard_dirty write.c:10747 → efs_client_lost_note ops.c:505. | — |
| `g_unit_mu` | `g_putid_mu` | report_units_shape write.c:11546 → unit_chunk_state write.c:11425. | — |
| `g_unit_mu` | `state_mu` | unit_gate_raise write.c:11119 → efs_watch_set progress.c:234. | — |
| `g_wb.mu` | `state_mu` | efs_wb_thread efs_fuse/writeback.c:284 → efs_watch_set progress.c:234. | — |
| `put_win_mu` | `state_mu` | put_win_open put_window.c:73–76 → efs_watch_set progress.c:234. | — |
| `rw_span.c::g_mu` | `state_mu` | span_wait rw_span.c:59 → efs_watch_set progress.c:234 (caller-held span mutex). | — |
| `session_start_mu` | `opid_mu` | efs_client_session_start inode_rpc.c:2919,2927 → session_start_once inode_rpc.c:2879 → efs_client_publication_id inode_rpc.c:363 (identity helper). | — |
| `sweep_mu` | `commit_group.mu` | efs_client_stripe_note data_commit.c:244 → stripe_prove data_commit.c:631. | — |
| `sweep_mu` | `commit_mu` | efs_client_stripe_note data_commit.c:239–240. | — |

The RDMA registration lock `g_zc_lock` is declared outside the client directory at [`src/common/rdma.c:205`](../../../src/common/rdma.c). The stop-gate reversal belongs to the same server thread: it retains the write gate across commands and reacquires the control mutex to dispatch a later command.
