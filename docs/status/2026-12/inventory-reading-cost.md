# Client function reading cost

Base `7c4f50cab`. The table ranks the top 50 of 1,832 function definitions found
under `src/client/` by own lines plus direct callee lines, descending. Ties
use repository path and starting line. The physical span runs from the
definition's first line through its closing line, inclusive, and includes
comments, blank lines, and conditional code within that span.

The scan uses the unpreprocessed source. The callee column sums each distinct
definition reached by a named call in the body once, even when several call
sites reach it. It includes definitions in `src/client/` and `include/`,
including header inlines. It prefers definitions in the caller's file and
otherwise matches a unique eligible definition file by name. It includes
source-visible alternative definitions in that file. The sum stops at one
call edge. Macro calls contribute only when the spelled name resolves to a
function definition. Calls through function pointers, callback dispatch,
ambiguous names, and calls whose definitions are outside the scanned paths
contribute zero lines.

The last two columns describe the function's own body. Globals include
references to file-scope objects and function-local statics, including
thread-local objects. Locks include explicit lock operations and recognized
lock wrappers at the call site. A dash means the scan identified no entry.
The source-level counts and references are estimates across build variants.
Graphify was used for navigation. The table was measured from the pinned
source with Tree-sitter for C and the Python AST for Python.

| Function | File and line | Own lines | Direct callee lines | Globals touched | Locks touched |
| --- | --- | ---: | ---: | --- | --- |
| `report_dirty_ino_run` | `src/client/write.c:3626` | 752 | 1503 | `efs_last_unknown_report`, `efs_reclaimed_report`, `g_client`, `g_idirty_n`, `pub_slots`, `t_report_refused`, `t_report_unsized`, `t_run_progress`, `t_shape_capped` | `&g_client.dirty_mu`, `report snapshot guard (only_ino)` |
| `rpc_send_recv_shard_once` | `src/client/inode_rpc.c:1251` | 320 | 970 | `g_client`, `g_read_routes`, `rpc_tl_answer_nid`, `rpc_tl_answer_status`, `rpc_tl_busy_to_caller`, `rpc_tl_lost`, `rpc_tl_sent` | — |
| `report_dirty_ino_complete` | `src/client/write.c:4393` | 160 | 982 | `t_bg_report`, `t_report_unsized`, `t_run_progress`, `t_unit_gate` | — |
| `put_fragments_parallel_once` | `src/client/write.c:5422` | 495 | 504 | `g_client` | — |
| `dcache_put_now_budgeted` | `src/client/write.c:7341` | 239 | 747 | `efs_put_snap_order`, `g_client`, `g_dcache`, `t_slot_put` | `&g_client.idx_mu`, `client directory lock (ino)`, `dcache_mu(sl)`, `dcache_mu(ts)` |
| `rpc_send_recv_dual_once` | `src/client/inode_rpc.c:4565` | 205 | 735 | `rpc_tl_answer_nid`, `rpc_tl_answer_status`, `rpc_tl_avoid`, `rpc_tl_lost`, `rpc_tl_sent` | — |
| `put_fragments_parallel_run` | `src/client/write.c:6145` | 214 | 675 | — | — |
| `append_reserve_offset` | `src/client/efs_fuse/append.c:1007` | 288 | 572 | `g_client`, `t_shared_keep`, `t_shared_kept`, `t_shared_off` | `&g_client.idx_mu`, `append inode qlock (ino)`, `client directory lock (ino)` |
| `dcache_flush_slot_inner_budgeted` | `src/client/write.c:9982` | 270 | 580 | `g_client`, `g_dcache`, `t_slot_put` | `dcache_io_mu(s)`, `dcache_mu(s)` |
| `main` | `src/client/efs_fuse/main.c:1028` | 204 | 632 | `g_client`, `g_mountpoint`, `g_perf_path`, `g_perf_want`, `g_strace_path`, `g_strace_want`, `g_unclean_lost`, `g_unclean_other`, `g_unclean_reason`, `g_unmount_unclean` | `&g_client.lock` |
| `main` | `src/client/efs_bench.c:1215` | 309 | 520 | `g_chunk_seq`, `g_client`, `g_perf_pid` | `&g_client.lock` |
| `efs_client_rpc_getchunks_fileid` | `src/client/inode_rpc.c:3749` | 135 | 660 | — | — |
| `client_read_run` | `src/client/read.c:2714` | 328 | 435 | `efs_client_strict_ino`, `g_client`, `t_seq_ino`, `t_seq_next`, `t_seq_run` | `&g_client.idx_mu`, `client directory lock (ino)` |
| `efs_fuse_destroy` | `src/client/efs_fuse/main.c:86` | 165 | 544 | `g_drain_chunks_left`, `g_drain_gave_up`, `g_unclean_other`, `g_unmount_unclean` | — |
| `stripe_prove` | `src/client/data_commit.c:526` | 323 | 343 | `commit_mu`, `g_bucket`, `g_st`, `node_acked` | `&commit_mu`, `&group.mu` |
| `meta_worker` | `src/client/efs_bench.c:755` | 159 | 507 | `g_client` | — |
| `efs_fuse_create_at` | `src/client/efs_fuse/namespace.c:108` | 184 | 474 | `g_client` | — |
| `stale_repull_replay` | `src/client/write.c:2507` | 233 | 410 | `dbg_s` | — |
| `rpc_resolve_identified` | `src/client/inode_rpc.c:1582` | 45 | 596 | `rpc_tl_lost` | — |
| `put_chunk_fanout` | `src/client/efs_bench.c:105` | 247 | 388 | `tls_msg_size`, `tls_msgs` | — |
| `put_fragments_parallel_body` | `src/client/write.c:6366` | 138 | 496 | `efs_put_snap_order`, `g_put_refusals` | — |
| `dcache_replay_stale_ex_budgeted` | `src/client/write.c:12777` | 218 | 395 | — | `dcache_io_mu(s)`, `dcache_mu(s)` |
| `chunk_get_worker` | `src/client/read.c:1763` | 124 | 485 | `g_client`, `holes`, `last_us` | `&g_client.idx_mu` |
| `fuse_write_admit_run` | `src/client/efs_fuse/write.c:47` | 238 | 364 | — | — |
| `efs_fuse_getattr_ino` | `src/client/efs_fuse/getattr.c:32` | 121 | 477 | `g_client` | — |
| `rpc_put_ticket` | `src/client/inode_rpc.c:3303` | 107 | 465 | `tag` | — |
| `efs_client_decode_placed_chunk_attempts` | `src/client/read.c:484` | 269 | 285 | `failures`, `g_client`, `read_frag_prof`, `read_frag_prof_once`, `read_peer_order` | `&g_client.idx_mu` |
| `efs_fuse_main_mt` | `src/client/efs_fuse/main.c:1270` | 213 | 333 | `efs_client_size_cut_hook`, `efs_ll_ops`, `g_boot_deadline_ms`, `g_boot_silent`, `g_client`, `g_fuse_ready_wr`, `g_fuse_se`, `g_perf_path`, `g_perf_pid`, `g_perf_want`, `g_strace_path`, `g_strace_pid`, `g_strace_want` | — |
| `efs_client_read` | `src/client/read.c:3256` | 36 | 501 | `efs_client_strict_ino` | — |
| `dcache_steal_dirty_budgeted` | `src/client/write.c:9456` | 187 | 349 | `g_dcache` | `dcache_io_mu(s)`, `dcache_mu(s)` |
| `run_meta_bench` | `src/client/efs_bench.c:996` | 195 | 340 | `g_client`, `g_perf_pid` | — |
| `commit_one` | `src/client/data_commit.c:315` | 62 | 466 | — | `&j->group->mu` |
| `efs_client_rpc_readdir_cur` | `src/client/inode_rpc.c:2403` | 141 | 375 | `g_client` | — |
| `fuse_setattr_held` | `src/client/efs_fuse/lookup.c:528` | 41 | 471 | `efs_client_metadata_seq` | — |
| `query_snapshot_rpc` | `src/client/inode_rpc.c:5255` | 64 | 448 | — | — |
| `fuse_append_prepared` | `src/client/efs_fuse/write.c:355` | 22 | 489 | — | `append inode qlock (ino)` |
| `efs_metadata_begin` | `src/client/efs_fuse/delegation.c:1916` | 124 | 376 | `attr_call`, `attr_wakes`, `mu`, `resuming_attr`, `t_req` | `&mu` |
| `efs_fuse_write_buf` | `src/client/efs_fuse/write.c:1024` | 48 | 438 | — | — |
| `delegation_query` | `src/client/inode_rpc.c:5455` | 81 | 405 | — | — |
| `efs_client_rpc_report_resolve` | `src/client/inode_rpc.c:4873` | 171 | 313 | `efs_capture_shared_report`, `efs_last_unknown_report`, `g_client`, `rpc_tl_avoid`, `rpc_tl_sent` | — |
| `efs_client_rpc_degraded_mark` | `src/client/inode_rpc.c:3438` | 65 | 417 | — | — |
| `get_fragment_run` | `src/client/read.c:931` | 92 | 384 | `g_client` | `&g_client.idx_mu` |
| `efs_client_rpc_setattr` | `src/client/inode_rpc.c:4028` | 122 | 348 | `efs_client_metadata_seq`, `rpc_tl_busy_to_caller` | — |
| `efs_wb_thread` | `src/client/efs_fuse/writeback.c:268` | 149 | 309 | `g_wb` | `&g_wb.mu`, `efs_wb_ino_lock(job.ino)` |
| `session_revoke_submit` | `src/client/inode_rpc.c:5340` | 68 | 390 | — | — |
| `efs_fuse_write` | `src/client/efs_fuse/write.c:737` | 44 | 407 | — | — |
| `view_round` | `src/client/node_cache.c:413` | 33 | 397 | `g_client`, `g_view` | `&g_view.mu` |
| `efs_client_read_open` | `src/client/read.c:3295` | 30 | 400 | `efs_client_strict_ino` | — |
| `efs_fuse_lookup_at` | `src/client/efs_fuse/lookup.c:316` | 119 | 307 | `collisions`, `g_client`, `k159_armed_n`, `t_req` | — |
| `efs_open_acquire_fileid_run` | `src/client/efs_fuse/open.c:762` | 88 | 334 | `g_client`, `g_open_mu`, `t_open_read_size` | `&g_open_mu`, `open_edge_mu(ino)` |
