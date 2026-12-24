# Implicit state in write.c

Base revision `7c4f50cab06a43e30888eedeaf47200aed014581`. This inventory covers the 80 largest definitions in [`src/client/write.c`](../../../src/client/write.c) by inclusive source span, with earlier definitions winning size ties. The cutoff is 34 lines. The selection includes fault-only definitions. Line numbers point to the function names at the base revision.

The table records accesses in each body, including through identifiable aliases to shared objects, and effects exposed by state, lock and wait adapters. It stops short of expanding the full call graph. Globals are counted by distinct declaration, including persistent function-local statics. Struct members roll up to their root object. Mutex operations are recorded as synchronization rather than application-data writes. `stderr` is listed under its portable source name. TLS entries include reads and writes, with PUT phase entries conditional on `EFS_PUT_PHASE_DIAGNOSTICS`. Locks include explicit acquisitions, wait reacquisitions and argument-based locks acquired by the body. A dash means no entry within this scope. Rows sort by descending number of globals written, then by source line.

| Function | Line | Globals read | Globals written | Locks taken | Thread-local variables used |
| --- | ---: | --- | --- | --- | --- |
| `report_fault_hold` | 2974 | `fail_sync`, `held`, `ms`, `mu`, `read`, `slow` | `fail_sync`, `held`, `ms`, `read`, `slow` | `mu` | — |
| `efs_client_unit_begin` | 11213 | `g_unit_dead`, `g_unit_gates`, `g_unit_mu`, `g_unit_version`, `g_unit_writer_seq`, `g_unit_writers`, `g_units` | `g_unit_dead`, `g_unit_version`, `g_unit_writer_seq`, `g_unit_writers`, `g_units` | `g_unit_mu` | `t_scope` |
| `efs_client_report_admit` | 1718 | `g_client`, `report_admit_ms`, `report_limit_bytes`, `report_limit_records`, `report_reserved`, `report_room`, `report_timeouts`, `report_waits`, `stderr` | `report_reserved`, `report_room`, `report_timeouts`, `report_waits` | `g_client.dirty_mu`, `g_client.dirty_mu (reacquire)`, `progress.c state_mu` | `network RPC deadline (accessor)`, `report_request_records`, `t_scope` |
| `report_dirty_ino_complete` | 4393 | `g_unit_gates`, `g_unit_gen`, `g_unit_mu`, `g_unit_raised`, `g_unit_sleepers`, `stderr` | `g_unit_cv`, `g_unit_gates`, `g_unit_gen`, `g_unit_raised` | `g_unit_mu` | `network RPC deadline (accessor)`, `t_bg_report`, `t_report_unsized`, `t_run_progress`, `t_scope`, `t_unit_gate` |
| `report_units_shape` | 11481 | `g_unit_gates`, `g_unit_gen`, `g_unit_mu`, `g_unit_sleepers`, `g_units` | `g_unit_cv`, `g_unit_gates`, `g_unit_gen`, `g_units` | `g_unit_mu` | `t_shape_capped`, `t_unit_gate`, `unit_sort_recs` |
| `efs_client_append_stage_enter` | 11782 | `g_client`, `g_dcache`, `g_dcache_once`, `g_unit_dead`, `g_unit_mu`, `pub_slots` | `g_dcache`, `g_dcache_once`, `g_unit_dead`, `pub_slots` | `g_client.dirty_mu`, `g_dcache.shard[]`, `g_dcache_once (first use)`, `g_unit_mu` | — |
| `efs_client_append_stage_commit` | 11882 | `g_client`, `g_dcache`, `g_dcache_once`, `g_unit_mu`, `g_unit_version`, `stderr` | `g_client`, `g_dcache`, `g_dcache_once`, `g_unit_version` | `g_client.dir_lock[]`, `g_client.idx_mu`, `g_dcache.shard[]`, `g_dcache_once (first use)`, `g_unit_mu` | `t_dir_held` |
| `putid_note` | 674 | `g_putid`, `g_putid_live`, `g_putid_mask`, `g_putid_mu`, `said`, `stderr` | `g_putid`, `g_putid_live`, `said` | `g_putid_mu` | — |
| `pub_get_locked` | 1509 | `pub_cv`, `pub_queue`, `pub_room` | `pub_cv`, `pub_queue`, `pub_room` | `g_client.dirty_mu (reacquire)`, `progress.c state_mu` | `t_scope` |
| `efs_client_stop_meta_flush` | 4814 | `g_client`, `g_idirty_n` | `g_client`, `g_shutdown_meta`, `g_shutdown_unstored` | `g_client.dirty_mu`, `g_client.meta_flush_mu` | `t_scope` |
| `dgobj_note` | 5237 | `g_dgobj`, `g_dgobj_live`, `g_dgobj_mask`, `g_dgobj_mu`, `g_dgobj_used` | `g_dgobj`, `g_dgobj_live`, `g_dgobj_used` | `g_dgobj_mu` | — |
| `dcache_pin_ensure` | 6902 | `g_dcache_pin_counts`, `g_dcache_pin_keys`, `g_dcache_pin_mask` | `g_dcache_pin_counts`, `g_dcache_pin_keys`, `g_dcache_pin_mask` | — | — |
| `dcache_pin_release` | 6963 | `g_dcache_pin_count`, `g_dcache_pin_counts`, `g_dcache_pin_keys`, `g_dcache_pin_mask`, `g_dcache_pin_mu` | `g_dcache_pin_count`, `g_dcache_pin_counts`, `g_dcache_pin_keys` | `g_dcache_pin_mu` | — |
| `dcache_put_now_budgeted` | 7341 | `g_client`, `g_dcache`, `g_dcache_once`, `stderr` | `g_client`, `g_dcache`, `g_dcache_once` | `g_client.dir_lock[]`, `g_client.idx_mu`, `g_dcache.shard[]`, `g_dcache_once (first use)` | `efs_put_snap_order`, `t_dir_held`, `t_slot_put` |
| `dcache_steal_dirty_budgeted` | 9456 | `g_dcache`, `g_dcache_once`, `g_dcache_seq`, `stderr` | `g_dcache`, `g_dcache_once`, `g_dcache_seq` | `g_dcache.shard[]`, `g_dcache.shard_io[]`, `g_dcache_once (first use)` | — |
| `dcache_flush_slot_inner_budgeted` | 9982 | `g_client`, `g_dcache`, `g_dcache_once`, `g_dcache_seq`, `stderr` | `g_dcache`, `g_dcache_once`, `g_dcache_seq` | `g_dcache.shard[]`, `g_dcache.shard_io[]`, `g_dcache_once (first use)` | `t_slot_put` |
| `replay_span_without_body` | 12635 | `g_dcache`, `g_dcache_once`, `g_dcache_seq`, `g_putid`, `g_putid_mask`, `g_putid_mu`, `stderr` | `g_dcache`, `g_dcache_once`, `g_dcache_seq` | `g_dcache.shard[]`, `g_dcache_once (first use)`, `g_putid_mu` | — |
| `dcache_replay_stale_ex_budgeted` | 12777 | `g_dcache`, `g_dcache_once`, `g_dcache_seq`, `stderr` | `g_dcache`, `g_dcache_once`, `g_dcache_seq` | `g_dcache.shard[]`, `g_dcache.shard_io[]`, `g_dcache_once (first use)` | — |
| `dcache_reclaim_main` | 13087 | `g_dcache`, `g_dcache_once`, `g_reclaim` | `g_dcache`, `g_dcache_once`, `g_reclaim` | `g_dcache.shard[]`, `g_dcache_once (first use)`, `g_reclaim.mu`, `g_reclaim.mu (reacquire)` | — |
| `efs_client_mark_chunk_dirty` | 1902 | `g_client`, `g_idirty` | `g_client`, `g_idirty` | `g_client.dirty_mu` | — |
| `efs_dcache_bind_writer_run` | 7950 | `g_dcache`, `g_dcache_once` | `g_dcache`, `g_dcache_once` | `g_dcache.shard[]`, `g_dcache_once (first use)` | — |
| `efs_dcache_publication_request_ticketed` | 8197 | `g_dcache`, `g_dcache_once` | `g_dcache`, `g_dcache_once` | `g_dcache.shard[]`, `g_dcache_once (first use)` | — |
| `efs_dcache_consume_publication` | 8257 | `g_dcache`, `g_dcache_once` | `g_dcache`, `g_dcache_once` | `g_dcache.shard[]`, `g_dcache_once (first use)` | — |
| `dcache_drop_locked` | 8357 | `g_dcache`, `g_dcache_once`, `stderr` | `g_dcache`, `g_dcache_once` | `g_dcache.shard[]`, `g_dcache_once (first use)` | — |
| `dcache_patch` | 8545 | `g_dcache`, `g_dcache_once`, `stderr` | `g_dcache`, `g_dcache_once` | `g_dcache.shard[]`, `g_dcache_once (first use)` | — |
| `dcache_load_and_patch` | 8665 | `g_dcache`, `g_dcache_once` | `g_dcache`, `g_dcache_once` | `g_dcache.shard[]`, `g_dcache_once (first use)` | — |
| `dcache_patch_sparse` | 8881 | `g_dcache`, `g_dcache_once`, `stderr` | `g_dcache`, `g_dcache_once` | `g_dcache.shard[]`, `g_dcache_once (first use)` | — |
| `efs_dcache_admit_lane_write_run` | 9107 | `g_dcache`, `g_dcache_once` | `g_dcache`, `g_dcache_once` | `g_dcache.shard[]`, `g_dcache_once (first use)` | — |
| `dcache_merge_owned` | 9166 | `g_dcache`, `g_dcache_once`, `g_dcache_seq`, `stderr` | `g_dcache`, `g_dcache_once` | `g_dcache.shard[]`, `g_dcache_once (first use)` | — |
| `dcache_flush_keep` | 9664 | `g_dcache`, `g_dcache_once`, `stderr` | `g_dcache`, `g_dcache_once` | `g_dcache.shard[]`, `g_dcache_once (first use)` | — |
| `dcache_flush_ino_pass` | 10343 | `g_dcache`, `g_dcache_once` | `g_dcache`, `g_dcache_once` | `g_dcache_once (first use)` | `network RPC deadline (accessor)` |
| `dcache_flush_owned_pass` | 10489 | `g_dcache`, `g_dcache_once`, `stderr` | `g_dcache`, `g_dcache_once` | `g_dcache_once (first use)` | `network RPC deadline (accessor)` |
| `efs_dcache_drain_pending` | 10681 | `g_dcache`, `g_dcache_once` | `g_dcache`, `g_dcache_once` | `g_dcache.shard[]`, `g_dcache_once (first use)` | `network RPC deadline (accessor)` |
| `efs_dcache_discard_dirty` | 10726 | `g_dcache`, `g_dcache_once`, `g_unit_mu` | `g_dcache`, `g_dcache_once` | `g_dcache.shard[]`, `g_dcache_once (first use)`, `g_unit_mu` | — |
| `dcache_object_of` | 10784 | `g_dcache`, `g_dcache_once` | `g_dcache`, `g_dcache_once` | `g_dcache.shard[]`, `g_dcache_once (first use)` | — |
| `dcache_unpublished_from` | 10851 | `g_dcache`, `g_dcache_once` | `g_dcache`, `g_dcache_once` | `g_dcache.shard[]`, `g_dcache_once (first use)` | — |
| `unit_wait_idle` | 11331 | `g_unit_cv`, `g_unit_mu`, `g_unit_sleepers`, `g_unit_writer_seq`, `g_unit_writers` | `g_unit_cv`, `g_unit_sleepers` | `g_unit_mu`, `g_unit_mu (reacquire)`, `progress.c state_mu` | `t_scope` |
| `dcache_note_committed` | 11969 | `g_dcache`, `g_dcache_once` | `g_dcache`, `g_dcache_once` | `g_dcache.shard[]`, `g_dcache_once (first use)` | — |
| `dcache_cycle_verdict` | 12107 | `g_dcache`, `g_dcache_once`, `stderr` | `g_dcache`, `g_dcache_once` | `g_dcache.shard[]`, `g_dcache_once (first use)` | — |
| `report_drop_chunk` | 12381 | `g_dcache`, `g_dcache_once` | `g_dcache`, `g_dcache_once` | `g_dcache.shard[]`, `g_dcache_once (first use)` | — |
| `put_pool_ensure` | 13483 | `g_put_init`, `g_put_pool`, `g_put_sh` | `g_put_pool`, `g_put_sh` | `g_put_init`, `g_put_sh[s].mu`, `progress.c state_mu` | — |
| `dirty_snap_save_locked` | 2106 | `g_client`, `g_idirty` | `g_client` | — | `t_shared_call` |
| `stale_repull_replay` | 2507 | `dbg_s`, `stderr` | `dbg_s` | — | — |
| `report_hold_unsized` | 3056 | `logged`, `stderr` | `logged` | — | — |
| `report_claim_sizes` | 3110 | `logged`, `stderr` | `logged` | — | — |
| `report_dirty_ino_run` | 3626 | `g_client`, `g_idirty`, `g_idirty_n`, `pub_slots`, `stderr` | `pub_slots` | `g_client.dir_lock[]`, `g_client.dirty_mu`, `g_client.idx_mu (per inode)`, `g_client.lock` | `efs_last_unknown_report`, `efs_reclaimed_report`, `network RPC deadline (accessor)`, `t_dir_held`, `t_report_idx`, `t_report_refused`, `t_report_unsized`, `t_run_progress`, `t_shape_capped` |
| `efs_client_drain_wait` | 4573 | `g_client`, `g_idirty_n`, `pub_cv` | `pub_cv` | `g_client.dirty_mu`, `g_client.dirty_mu (reacquire)`, `progress.c state_mu` | `t_scope` |
| `meta_flush_queue` | 4645 | `g_client` | `g_client` | `g_client.meta_flush_mu` | — |
| `meta_flush_main` | 4715 | `g_client` | `g_client` | `g_client.meta_flush_mu`, `g_client.meta_flush_mu (reacquire)` | — |
| `efs_client_enable_meta_batch` | 4764 | `g_client` | `g_client` | `g_client.dirty_mu` | — |
| `dcache_note_size` | 8742 | `g_client` | `g_client` | `g_client.dir_lock[]`, `g_client.idx_mu` | `t_dir_held` |
| `dcache_take` | 8923 | `g_dcache`, `g_dcache_seq`, `stderr` | `g_dcache` | — | — |
| `dcache_store_owned_locked` | 9058 | `g_dcache` | `g_dcache` | — | — |
| `report_cut_units` | 12292 | `g_unit_mu`, `g_units` | `g_units` | `g_unit_mu` | — |
| `efs_dcache_take_back` | 12482 | `g_client`, `g_idirty`, `stderr` | `g_idirty` | `g_client.dir_lock[]`, `g_client.dirty_mu`, `g_client.idx_mu (per inode)`, `g_client.lock` | `t_dir_held`, `t_report_idx`, `t_shared_call` |
| `put_pool_thread` | 13433 | `g_put_pool`, `g_put_sh` | `g_put_sh` | `g_put_sh[si].mu`, `g_put_sh[si].mu (reacquire)`, `progress.c state_mu` | `network RPC deadline (accessor)`, `t_pressure_alloc`, `t_scope`, `tl_cohort`, `tl_cohort_queued` |
| `put_pool_submit` | 13560 | `g_put_pool`, `g_put_sh` | `g_put_sh` | `g_put_sh[si].mu`, `g_put_sh[si].mu (reacquire)`, `progress.c state_mu` | `network RPC deadline (accessor)`, `t_scope` |
| `put_pool_run` | 13638 | `g_put_pool` | `g_put_pool` | `bp.mu`, `bp.mu (reacquire)` | `network RPC deadline (accessor)`, `t_scope` |
| `write_chunks_no_replicate` | 13836 | `g_client` | `g_client` | `g_client.dir_lock[]`, `g_client.idx_mu` | `t_dir_held` |
| `u1_fault_hold` | 48 | `stderr` | — | — | `errno`, `network RPC deadline (accessor)` |
| `dirty_snap_take_record` | 2046 | — | — | — | — |
| `replay_fan_thread` | 2271 | — | — | `f->mu` | `efs_replay_source`, `network RPC deadline (accessor)`, `t_bg_report`, `t_pressure_alloc`, `t_scope` |
| `replay_fan_run` | 2336 | — | — | — | `network RPC deadline (accessor)`, `t_bg_report`, `t_scope` |
| `stale_retry_owned` | 2428 | `g_putid`, `g_putid_mask`, `g_putid_mu` | — | `g_putid_mu` | — |
| `report_cut_files` | 2898 | `g_unit_mu` | — | `g_unit_mu` | `t_unit_gate` |
| `report_replay_snapshot` | 3210 | — | — | — | — |
| `put_recv_reply` | 5109 | — | — | — | `t_bg_report` |
| `put_fragments_parallel_once` | 5422 | `g_client`, `stderr` | — | — | `network RPC deadline (accessor)` |
| `reroute_untried_fragments` | 6010 | `g_client` | — | — | — |
| `put_fragments_parallel_run` | 6145 | `stderr` | — | — | `network RPC deadline (accessor)`, `pp_depth`, `pp_slot`, `t_scope` |
| `put_fragments_parallel_body` | 6366 | `stderr` | — | — | `efs_put_snap_order`, `g_put_refusals`, `network RPC deadline (accessor)`, `pp_depth`, `pp_slot`, `t_scope` |
| `hash_write_fragments` | 6526 | — | — | — | — |
| `dcache_try_patch_run` | 8830 | — | — | — | — |
| `dcache_apply_init` | 9016 | `g_dcache_seq`, `stderr` | — | — | — |
| `span_of` | 9372 | — | — | — | — |
| `flush_pipe_add` | 9880 | — | — | — | — |
| `efs_dcache_flush_ino` | 10604 | `g_dcache_seq`, `stderr` | — | — | `t_scope` |
| `efs_client_append_stage_alloc` | 11740 | `g_unit_mu`, `g_units` | — | `g_unit_mu` | — |
| `report_drop_rest` | 12521 | `g_dcache` | — | `g_dcache.shard[]` | — |
| `chunk_put_worker` | 13711 | — | — | — | — |
