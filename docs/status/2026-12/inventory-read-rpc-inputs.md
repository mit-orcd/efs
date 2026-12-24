# Non-argument state in client reads and inode RPCs

Source base `f86db27ba9b66eef43efcb406d64ad1793f29c61`. The tables include every function definition in both files, including conditional definitions. Line numbers identify the function name at that base.

The rows cover explicit accesses in the function and state reached through local aliases, inline helpers and dedicated state accessors identified at the call site. General callees, callbacks and worker bodies have their own effects. Opaque I/O calls are outside the static inventory. An em dash indicates no entry in this scope. Function-local statics are labeled `local`. The lock column includes lock attempts, condition-wait reacquisition and once guards. Lock acquisition and condition signaling alone do not count as global writes. Thread-local storage is listed separately from shared objects. Environment reads and stream handles are shown where explicit. The inventory covers named process state. Kernel, allocator, network and filesystem internals are outside its scope.

Rows are sorted by decreasing count of distinct shared objects written, with source order for ties. Fields and array elements of one global count once. A conditional write counts even when the path is rarely taken. Source inspection only. Runtime, mounted and host tests are NOTRUN.

## `src/client/read.c`

All 82 definitions.

| Function | Line | Globals read | Globals written | Locks taken | Thread-local variables used |
| --- | ---: | --- | --- | --- | --- |
| `decode_frag_scratch` | 96 | `process environment`, `reply_buffers_fault_count`, `reply_buffers_fault_kind`, `reply_buffers_key`, `reply_buffers_key_error`, `reply_buffers_trace`, `stderr` | `reply_buffers_fault_count`, `reply_buffers_fault_kind`, `reply_buffers_key`, `reply_buffers_key_error`, `reply_buffers_once`, `reply_buffers_trace` | `reply_buffers_once (once)` | `pthread reply_buffers_key value` |
| `efs_client_decode_placed_chunk_attempts` | 484 | `g_client.export`, `g_client.local_node_id`, `local failures`, `process environment`, `read_frag_prof`, `read_frag_prof_once`, `read_peer_order`, `stderr` | `local failures`, `read_frag_prof`, `read_frag_prof_once`, `read_peer_order` | `g_client.idx_mu`, `read_frag_prof_once (once)` | `network.c net_deadline_ms` |
| `packed_short` | 429 | `local said_id`, `local said_ms`, `stderr` | `local said_id`, `local said_ms` | — | — |
| `fetch_published_once` | 890 | `g_client.export`, `g_client.export.chunk_size`, `local last_us`, `local n`, `stderr` | `local last_us`, `local n` | `g_client.idx_mu` | — |
| `rdcache_steal_body` | 1190 | `g_rdcache.e`, `g_rdcache.mu`, `g_rdcache.mu_ready`, `g_rdcache_steal_cursor` | `g_rdcache.cv`, `g_rdcache.e`, `g_rdcache.mu`, `g_rdcache.mu_ready`, `g_rdcache_steal_cursor` | `g_rdcache.mu[stripe]`, `g_rdcache_init_mu` | — |
| `chunk_get_worker` | 1763 | `g_client.export`, `g_client.export.chunk_size`, `g_client.export_id`, `local holes`, `local last_us`, `stderr` | `local holes`, `local last_us` | `g_client.idx_mu` | — |
| `get_pool_ensure` | 1969 | `g_get_pool.ready`, `g_get_pool.tids`, `g_get_sh` | `g_get_pool.nworkers`, `g_get_pool.ready`, `g_get_pool.shutdown`, `g_get_pool.tids`, `g_get_sh`, `g_get_sh.cv`, `g_get_sh.mu` | `g_get_init`, `g_get_sh[i].mu` | — |
| `efs_client_read_pools_stop` | 2022 | `g_get_pool.nworkers`, `g_get_pool.ready`, `g_get_pool.tids`, `g_get_sh` | `g_get_pool.nworkers`, `g_get_pool.ready`, `g_get_pool.shutdown`, `g_get_sh`, `g_get_sh.cv`, `g_get_sh.mu` | `g_get_init`, `g_get_sh[i].mu` | — |
| `get_pool_run_budgeted` | 2048 | `g_get_pool.nworkers`, `g_get_pool.rr`, `g_get_pool.shutdown`, `g_get_sh.count`, `g_get_sh.cv`, `g_get_sh.mu`, `g_get_sh.tail` | `g_get_pool.rr`, `g_get_sh.count`, `g_get_sh.q`, `g_get_sh.tail` | `bp.mu`, `g_get_sh[si].mu` | `network.c net_deadline_ms` |
| `get_pool_try_submit` | 2122 | `g_get_pool.nworkers`, `g_get_pool.rr`, `g_get_pool.shutdown`, `g_get_sh.count`, `g_get_sh.tail` | `g_get_pool.rr`, `g_get_sh.count`, `g_get_sh.q`, `g_get_sh.tail` | `g_get_sh[si].mu` | — |
| `read_view_paired` | 2556 | `g_client.conn_pool_size`, `g_client.export.chunk_size`, `read_known`, `read_pairs` | `read_known`, `read_pairs` | `read_known_mu` | `efs_client_strict_ino` |
| `read_frag_prof_init` | 109 | `process environment` | `read_frag_prof` | — | — |
| `get_one_reply` | 130 | `local refused`, `stderr` | `local refused` | — | — |
| `efs_client_fetch_published_chunk_obs` | 778 | `g_client.export`, `local last_log_us`, `stderr` | `local last_log_us` | `g_client.idx_mu` | — |
| `rdcache_ensure` | 1082 | `g_rdcache.mu_ready` | `g_rdcache.cv`, `g_rdcache.mu`, `g_rdcache.mu_ready` | `g_rdcache_init_mu` | — |
| `rdcache_mu` | 1112 | `g_rdcache.mu`, `g_rdcache.mu_ready` | `g_rdcache.cv`, `g_rdcache.mu`, `g_rdcache.mu_ready` | `g_rdcache_init_mu` | — |
| `efs_rdcache_trim` | 1120 | `g_rdcache.e`, `g_rdcache.mu_ready` | `g_rdcache.cv`, `g_rdcache.e`, `g_rdcache.mu`, `g_rdcache.mu_ready` | `g_rdcache.mu[sh]`, `g_rdcache_init_mu` | — |
| `efs_rdcache_get` | 1388 | `g_rdcache.e`, `g_rdcache.mu`, `g_rdcache.mu_ready`, `g_rdcache.tick` | `g_rdcache.cv`, `g_rdcache.e`, `g_rdcache.mu`, `g_rdcache.mu_ready`, `g_rdcache.tick` | `g_rdcache.mu[stripe]`, `g_rdcache_init_mu (lazy init)` | — |
| `efs_rdcache_copy` | 1414 | `g_rdcache.e`, `g_rdcache.mu`, `g_rdcache.mu_ready`, `g_rdcache.tick` | `g_rdcache.cv`, `g_rdcache.e`, `g_rdcache.mu`, `g_rdcache.mu_ready`, `g_rdcache.tick` | `g_rdcache.mu[stripe]`, `g_rdcache_init_mu (lazy init)` | — |
| `rdcache_put_inner` | 1442 | `g_rdcache.e`, `g_rdcache.mu`, `g_rdcache.mu_ready`, `g_rdcache.tick` | `g_rdcache.cv`, `g_rdcache.e`, `g_rdcache.mu`, `g_rdcache.mu_ready`, `g_rdcache.tick` | `g_rdcache.mu[stripe]`, `g_rdcache_init_mu (lazy init)` | — |
| `efs_rdcache_pin` | 1584 | `g_rdcache.e`, `g_rdcache.mu`, `g_rdcache.mu_ready`, `g_rdcache.tick` | `g_rdcache.cv`, `g_rdcache.e`, `g_rdcache.mu`, `g_rdcache.mu_ready`, `g_rdcache.tick` | `g_rdcache.mu[stripe]`, `g_rdcache_init_mu (lazy init)` | — |
| `efs_rdcache_unpin` | 1605 | `g_rdcache.e`, `g_rdcache.mu`, `g_rdcache.mu_ready` | `g_rdcache.cv`, `g_rdcache.e`, `g_rdcache.mu`, `g_rdcache.mu_ready` | `g_rdcache.mu[stripe]`, `g_rdcache_init_mu (lazy init)` | — |
| `efs_rdcache_invalidate` | 1618 | `g_rdcache.e`, `g_rdcache.mu`, `g_rdcache.mu_ready` | `g_rdcache.cv`, `g_rdcache.e`, `g_rdcache.mu`, `g_rdcache.mu_ready` | `g_rdcache.mu[stripe]`, `g_rdcache_init_mu (lazy init)` | — |
| `rdcache_exact` | 1686 | `g_rdcache.cv`, `g_rdcache.e`, `g_rdcache.mu`, `g_rdcache.mu_ready`, `g_rdcache.tick` | `g_rdcache.cv`, `g_rdcache.e`, `g_rdcache.mu`, `g_rdcache.mu_ready`, `g_rdcache.tick` | `g_rdcache.mu[stripe]`, `g_rdcache_init_mu (lazy init)` | — |
| `rdcache_claim` | 1714 | `g_rdcache.e`, `g_rdcache.mu`, `g_rdcache.mu_ready` | `g_rdcache.cv`, `g_rdcache.e`, `g_rdcache.mu`, `g_rdcache.mu_ready` | `g_rdcache.mu[stripe]`, `g_rdcache_init_mu (lazy init)` | — |
| `get_pool_thread` | 1926 | `g_client.export.chunk_size`, `g_get_pool.shutdown`, `g_get_sh.count`, `g_get_sh.head`, `g_get_sh.q` | `g_get_sh.count`, `g_get_sh.head` | `bp->mu`, `g_get_sh[si].mu` | — |
| `rdcache_hit` | 2157 | `g_rdcache.e`, `g_rdcache.mu`, `g_rdcache.mu_ready` | `g_rdcache.cv`, `g_rdcache.mu`, `g_rdcache.mu_ready` | `g_rdcache.mu[stripe]`, `g_rdcache_init_mu (lazy init)` | — |
| `rdcache_ready` | 2178 | `g_rdcache.mu`, `g_rdcache.mu_ready` | `g_rdcache.cv`, `g_rdcache.mu`, `g_rdcache.mu_ready` | `g_rdcache.mu[stripe]`, `g_rdcache_init_mu (lazy init)` | — |
| `rdcache_acquire` | 2192 | `g_rdcache.cv`, `g_rdcache.e`, `g_rdcache.mu`, `g_rdcache.mu_ready`, `g_rdcache.tick` | `g_rdcache.cv`, `g_rdcache.e`, `g_rdcache.mu`, `g_rdcache.mu_ready`, `g_rdcache.tick` | `g_rdcache.mu[stripe]`, `g_rdcache_init_mu (lazy init)` | — |
| `rdcache_cancel` | 2259 | `g_rdcache.e`, `g_rdcache.mu`, `g_rdcache.mu_ready` | `g_rdcache.cv`, `g_rdcache.e`, `g_rdcache.mu`, `g_rdcache.mu_ready` | `g_rdcache.mu[stripe]`, `g_rdcache_init_mu (lazy init)` | — |
| `read_known_note` | 2478 | `read_known` | `read_known` | `read_known_mu` | — |
| `efs_client_read_tagged` | 2500 | — | `read_tags` | `read_known_mu` | — |
| `read_ahead_map` | 2536 | `read_known` | `read_known` | `read_known_mu` | — |
| `data_chunk_size` | 25 | `g_client.export.chunk_size` | — | — | — |
| `data_frag_size` | 29 | `g_client.export.chunk_size` | — | — | — |
| `frag_ptrs` | 33 | — | — | — | — |
| `read_retry_pause` | 41 | — | — | — | `network.c net_deadline_ms` |
| `frag_get_thread` | 71 | — | — | — | — |
| `fragment_reply_verified` | 121 | — | — | — | — |
| `get_pair_start` | 171 | — | — | — | `network.c net_deadline_ms` |
| `get_two_parallel_run` | 196 | `g_client.export_id` | — | — | `network.c net_deadline_ms` |
| `get_two_parallel` | 304 | — | — | — | `network.c net_deadline_ms` |
| `read_peer_now_ms` | 324 | — | — | — | — |
| `packed_fetch_run` | 338 | `stderr` | — | — | `network.c net_deadline_ms` |
| `packed_fetch` | 400 | `read_frag_timeout_ms` | — | — | `network.c net_deadline_ms` |
| `read_reprobe_down` | 469 | — | — | — | `network.c net_deadline_ms` |
| `efs_client_fetch_published_chunk` | 764 | — | — | — | — |
| `fetch_mapping` | 840 | `g_client.export.chunk_size` | — | — | — |
| `get_fragment_run` | 931 | `g_client.export`, `g_client.export_id`, `stderr` | — | `g_client.idx_mu` | `network.c net_deadline_ms` |
| `efs_client_get_fragment` | 1028 | `read_frag_timeout_ms` | — | — | `network.c net_deadline_ms` |
| `rdcache_slot` | 1097 | — | — | — | — |
| `demand_read_alloc` | 1143 | — | — | — | `network.c net_deadline_ms` |
| `rdcache_find` | 1166 | `g_rdcache.e` | — | — | — |
| `rdcache_map_gen` | 1237 | `g_client.export` | — | `g_client.idx_mu` | — |
| `overlay_one_delta_ex` | 1259 | — | — | — | `network.c net_deadline_ms` |
| `overlay_one_delta` | 1336 | — | — | — | — |
| `efs_client_overlay_span` | 1345 | — | — | — | — |
| `overlay_chunk_deltas_ce` | 1354 | — | — | — | — |
| `efs_rdcache_put_owned` | 1565 | `g_client.export` | — | `g_client.idx_mu` | — |
| `get_budget_deadline` | 1652 | — | — | — | `network.c net_deadline_ms` |
| `get_wait_budget` | 1661 | — | — | `caller mutex (condition wait reacquires)` | `network.c net_deadline_ms` |
| `get_exact` | 1742 | — | — | — | — |
| `get_job_run` | 1888 | — | — | — | `network.c net_deadline_ms` |
| `get_pool_run` | 2105 | — | — | — | `network.c net_deadline_ms` |
| `read_ahead_group` | 2144 | — | — | — | — |
| `prefetch_ahead` | 2285 | `g_client.export`, `g_client.export.chunk_size` | — | `g_client.idx_mu` | — |
| `efs_client_prefetch_open` | 2337 | `g_client.export.chunk_size` | — | — | — |
| `maybe_prefetch` | 2347 | `g_client.export`, `g_client.export.chunk_size` | — | `g_client.idx_mu` | — |
| `refresh_end` | 2398 | `g_client.export.chunk_size` | — | — | — |
| `read_round_check` | 2420 | `g_client.export` | — | `g_client.idx_mu` | — |
| `read_known_slot` | 2473 | `read_known` | — | — | — |
| `efs_client_read_tag` | 2489 | `read_known` | — | `read_known_mu` | — |
| `read_held` | 2512 | `g_client.export`, `read_tags` | — | `g_client.idx_mu`, `read_known_mu` | — |
| `read_open_view` | 2613 | `g_client.export.chunk_size` | — | — | — |
| `efs_client_read_refs` | 2639 | `g_client.export`, `g_client.export.chunk_size` | — | `g_client.idx_mu` | `network.c net_deadline_ms`, `t_seq_ino`, `t_seq_next`, `t_seq_run` |
| `client_read_run` | 2714 | `g_client.export`, `g_client.export.chunk_size`, `stderr` | — | `directory lock stripe`, `g_client.idx_mu` | `efs_client_strict_ino`, `network.c net_deadline_ms`, `ops.c t_dir_held`, `t_seq_ino`, `t_seq_next`, `t_seq_run` |
| `shared_maps` | 3046 | `g_client.export_id` | — | — | — |
| `shared_window` | 3078 | — | — | — | — |
| `shared_read_moved` | 3090 | — | — | — | — |
| `shared_read_round` | 3097 | `g_client.export.chunk_size`, `g_client.export_id` | — | — | `network.c net_deadline_ms` |
| `efs_client_read` | 3256 | — | — | — | `efs_client_strict_ino`, `metrics.c mine / refused` |
| `efs_client_read_open` | 3295 | `g_client.export.chunk_size` | — | — | `efs_client_strict_ino`, `metrics.c mine / refused` |

## `src/client/inode_rpc.c`

All 192 definitions.

| Function | Line | Globals read | Globals written | Locks taken | Thread-local variables used |
| --- | ---: | --- | --- | --- | --- |
| `rpc_prof_add` | 187 | `efs_rpc_busy_n`, `efs_rpc_busy_n_op`, `efs_rpc_busy_us`, `efs_rpc_calls`, `efs_rpc_checkout_us`, `efs_rpc_checkout_wait_n`, `efs_rpc_last_dump_us`, `efs_rpc_n_op`, `efs_rpc_recv_us`, `efs_rpc_recv_us_op`, `efs_rpc_send_us`, `stderr` | `efs_rpc_busy_n`, `efs_rpc_busy_n_op`, `efs_rpc_busy_us`, `efs_rpc_calls`, `efs_rpc_checkout_us`, `efs_rpc_checkout_wait_n`, `efs_rpc_last_dump_us`, `efs_rpc_n_op`, `efs_rpc_recv_us`, `efs_rpc_recv_us_op`, `efs_rpc_send_us` | — | — |
| `rpc_fault_create_reply` | 1072 | `local generation`, `local identity`, `local ino`, `local original`, `local original_retained`, `local shard`, `local stage`, `process environment`, `stderr` | `local generation`, `local identity`, `local ino`, `local original`, `local original_retained`, `local shard`, `local stage` | `local mu` | — |
| `efs_client_receipt_collector_start` | 5804 | `stderr` | `col_cv`, `col_started`, `col_stop`, `col_thread`, `col_wake` | `col_mu` | — |
| `efs_client_append_turn_wait` | 418 | `g_client.opid_changes`, `opid_turn_order`, `opid_turn_used`, `opid_turns` | `opid_turn_order`, `opid_turn_used`, `opid_turns` | `opid_mu` | — |
| `rpc_create_target` | 1867 | `g_client.flock_token`, `local env_opid_trace_s`, `local env_opid_verbose_s`, `process environment`, `stderr` | `g_client.flock_token`, `local env_opid_trace_s`, `local env_opid_verbose_s` | — | `network.c net_deadline_ms` |
| `efs_client_session_end` | 5850 | `g_client.session_started`, `g_session_end_reason`, `stderr` | `g_client.session_fenced`, `g_session_end_reason`, `g_session_ending` | — | `network.c net_deadline_ms` |
| `opid_turn_cv_init` | 391 | — | `opid_cv`, `opid_turn_cv` | — | — |
| `opid_take_locked` | 451 | `g_client.opid_epoch`, `g_client.opid_inflight`, `g_client.opid_next`, `g_client.opid_uuid`, `local st_on_s`, `process environment`, `stderr` | `g_client.opid_inflight`, `g_client.opid_next`, `local st_on_s` | — | — |
| `opid_end` | 596 | `g_client.opid_changes`, `g_client.opid_inflight`, `g_client.wait_inflight`, `local env_opid_verbose_s`, `process environment`, `stderr` | `g_client.opid_changes`, `g_client.opid_inflight`, `g_client.wait_inflight`, `local env_opid_verbose_s` | `opid_mu` | — |
| `rpc_note_leader` | 785 | `efs_client_leader_moved`, `g_group_leader` | `g_group_leader`, `g_read_routes` | `g_read_routes.mu` | — |
| `rpc_forget_leader` | 821 | `g_group_leader` | `g_group_leader`, `g_read_routes` | `g_read_routes.mu` | — |
| `append_reply_fault` | 4156 | `local granted`, `local lost`, `process environment`, `stderr` | `local granted`, `local lost` | `local mu` | — |
| `efs_client_receipt_collector_stop` | 5829 | `col_started`, `col_thread` | `col_started`, `col_stop` | `col_mu` | — |
| `rpc_prof_enabled` | 176 | `efs_rpc_prof_on`, `process environment` | `efs_rpc_prof_on` | — | — |
| `opid_seed_locked` | 334 | `g_client`, `g_client.opid_next`, `g_client.opid_uuid` | `g_client.opid_epoch`, `g_client.opid_inflight`, `g_client.opid_next`, `g_client.opid_uuid` | — | — |
| `efs_client_put_id` | 369 | `g_client.opid_epoch`, `g_client.opid_uuid`, `g_client.put_next` | `g_client.put_next` | `opid_mu` | — |
| `opid_begin` | 514 | `g_client.opid_changes`, `g_client.opid_inflight`, `g_client.opid_next`, `local env_opid_verbose_s`, `process environment`, `stderr` | `local env_opid_verbose_s` | `opid_mu` | `network.c net_deadline_ms`, `progress.c t_scope` |
| `efs_client_opid_notify` | 659 | `g_client.opid_changes` | `g_client.opid_changes` | `opid_mu` | — |
| `rpc_send_recv_shard_once` | 1251 | `g_client.node_count`, `g_read_routes`, `process environment`, `stderr` | `g_read_routes` | `g_read_routes.mu` | `network.c net_deadline_ms`, `progress.c t_scope`, `rpc_tl_answer_nid`, `rpc_tl_answer_status`, `rpc_tl_busy_to_caller`, `rpc_tl_lost`, `rpc_tl_sent` |
| `vic_mut` | 1727 | `g_vic_epoch` | `g_vic_epoch` | — | — |
| `vic_note` | 1732 | `g_vic_epoch` | `g_vic.epoch`, `g_vic.gen`, `g_vic.ino`, `g_vic.nlink`, `g_vic.rev`, `g_vic.size` | `g_vic_mu` | — |
| `efs_client_session_admit` | 2004 | `g_client.append_session_epoch`, `g_client.append_session_shards`, `g_client.append_session_uuid` | `g_client.append_session_epoch`, `g_client.append_session_shards`, `g_client.append_session_uuid` | `opid_mu` | — |
| `efs_client_create_begin` | 2030 | `g_client.export_id`, `local env_opid_verbose_s`, `process environment`, `stderr` | `local env_opid_verbose_s` | — | — |
| `create_request_rpc` | 2058 | `local env_opid_trace_s`, `process environment`, `stderr` | `local env_opid_trace_s` | — | `network.c net_deadline_ms` |
| `efs_client_rpc_getattr_recv` | 2322 | `g_client.export_id`, `g_client.node_count` | `g_read_routes` | `g_read_routes.mu` | `efs_client_row_uncached`, `network.c net_deadline_ms` |
| `efs_client_session_fence` | 2805 | `g_client.opid_epoch`, `g_client.opid_uuid`, `g_client.session_fenced`, `stderr` | `g_client.session_fenced` | — | — |
| `efs_client_session_forget` | 2826 | `g_client.append_session_shards` | `g_client.append_session_shards` | `opid_mu` | — |
| `efs_client_session_usable` | 2854 | `g_client.session_fenced`, `session_proof_ms` | `session_proof_ms` | — | — |
| `session_start_once` | 2876 | `g_client.session_started` | `g_client.session_started` | — | — |
| `opid_try_begin` | 3010 | `local env_opid_verbose_s`, `process environment`, `stderr` | `local env_opid_verbose_s` | `opid_mu` | `network.c net_deadline_ms` |
| `efs_client_append_try_begin` | 3037 | `local env_opid_verbose_s`, `process environment`, `stderr` | `local env_opid_verbose_s` | — | — |
| `efs_client_wait_begin` | 3096 | `g_client.opid_epoch`, `g_client.opid_uuid`, `g_client.wait_inflight`, `g_client.wait_next` | `g_client.wait_inflight`, `g_client.wait_next` | `opid_mu` | `network.c net_deadline_ms` |
| `efs_client_lease_begin` | 3180 | `local env_opid_verbose_s`, `process environment`, `stderr` | `local env_opid_verbose_s` | — | — |
| `lease_request_result` | 3219 | `local env_opid_trace_s`, `process environment`, `stderr` | `local env_opid_trace_s` | — | — |
| `efs_client_rpc_unlink` | 3927 | `local env_opid_verbose_s`, `process environment`, `stderr` | `local env_opid_verbose_s` | — | — |
| `efs_client_rpc_rename_at` | 3972 | `local env_opid_verbose_s`, `process environment`, `stderr` | `local env_opid_verbose_s` | — | — |
| `efs_client_rpc_append_reserve` | 4183 | `g_client.opid_inflight`, `local env_opid_verbose_s`, `process environment`, `stderr` | `local env_opid_verbose_s` | `opid_mu` | — |
| `append_flagged` | 4246 | `g_client.opid_inflight`, `local verbose_s`, `process environment`, `stderr` | `local verbose_s` | `opid_mu` | — |
| `efs_client_rpc_link` | 4476 | `local env_opid_verbose_s`, `process environment`, `stderr` | `local env_opid_verbose_s` | — | — |
| `park_at` | 5415 | `unparked` | `parked` | `parked_mu` | — |
| `efs_client_delegation_unpark` | 5427 | `parked` | `unparked` | `parked_mu` | — |
| `session_revoke_submit_noted` | 5630 | `g_end_wait_reason`, `g_session_ending`, `local what`, `stderr` | `g_end_wait_reason` | — | — |
| `collect_idle_edge` | 5688 | — | `col_wake` | `col_mu` | — |
| `collect_once` | 5705 | `g_client.opid_epoch`, `g_client.opid_inflight`, `g_client.opid_next`, `g_client.opid_uuid`, `g_client.session_started`, `g_client.wait_inflight`, `g_client.wait_next`, `local logged`, `process environment`, `stderr` | `local logged` | `opid_mu` | `network.c net_deadline_ms` |
| `collect_worker` | 5759 | `col_stop`, `col_wake` | `col_wake` | `col_mu` | — |
| `rpc_prof_now_us` | 47 | — | — | — | — |
| `rpc_note_slow_ok` | 59 | `stderr` | — | — | — |
| `efs_client_rpc_set_busy_end_ms` | 90 | — | — | — | `rpc_tl_busy_end` |
| `rpc_busy_answered` | 94 | — | — | — | `network.c net_deadline_ms`, `rpc_tl_busy_end` |
| `rpc_identified` | 102 | — | — | — | — |
| `rpc_req_ident` | 119 | — | — | — | — |
| `rpc_resolve_ms` | 164 | — | — | — | — |
| `efs_client_rpc_resolve_budget_ms` | 171 | — | — | — | — |
| `rpc_status_to_efs` | 262 | — | — | — | — |
| `stale_retryable` | 298 | — | — | — | — |
| `stale_names_other` | 312 | — | — | — | — |
| `stale_to_caller` | 317 | — | — | — | — |
| `efs_client_publication_id` | 359 | `g_client.opid_epoch`, `g_client.opid_uuid` | — | `opid_mu` | — |
| `opid_room_locked` | 401 | `g_client.opid_inflight`, `g_client.opid_next` | — | — | — |
| `efs_client_opid_wait` | 633 | — | — | `opid_mu` | — |
| `efs_client_opid_sig` | 649 | `g_client.opid_changes` | — | `opid_mu` | — |
| `efs_client_opid_wait_changed` | 668 | `g_client.opid_changes` | — | `opid_mu` | — |
| `efs_client_append_end` | 680 | — | — | — | — |
| `opid_suffix` | 686 | — | — | — | — |
| `opid_refresh_window_ack` | 696 | `g_client.opid_epoch`, `g_client.opid_uuid` | — | `opid_mu` | — |
| `opid_refresh_ack` | 712 | `g_client.opid_inflight` | — | — | — |
| `opid_retry_ack` | 716 | — | — | — | — |
| `opid_refresh_wait_ack` | 726 | `g_client.wait_inflight` | — | — | — |
| `rpc_primary_conn` | 732 | `g_client.node_count`, `g_client.nodes` | — | — | — |
| `raft_group_voters` | 763 | — | — | — | — |
| `rpc_leader_of` | 800 | `g_group_leader` | — | — | — |
| `rpc_learn_leader` | 837 | — | — | — | — |
| `raft_voter_conn_skip` | 854 | `g_client.node_count` | — | — | — |
| `raft_voter_conn_avoid` | 895 | `g_client.node_count` | — | — | — |
| `raft_voter_conn` | 924 | — | — | — | — |
| `raft_dual_voter_conn` | 937 | `g_client.node_count` | — | — | — |
| `rpc_owner_conn_shard` | 964 | — | — | — | — |
| `rpc_hint_or_voter` | 975 | — | — | — | — |
| `rpc_hintless_refused` | 989 | `g_client.node_count` | — | — | — |
| `rpc_fault_xattr_reply` | 1017 | `process environment`, `stderr` | — | `local mu` | — |
| `rpc_fault_unlink_reply` | 1047 | `process environment`, `stderr` | — | — | — |
| `rpc_retry_peer` | 1151 | — | — | — | — |
| `rpc_type_mutates` | 1163 | — | — | — | — |
| `rpc_reply_wait_cut` | 1204 | — | — | — | — |
| `rpc_resolve_identified` | 1582 | `stderr` | — | — | `network.c net_deadline_ms`, `rpc_tl_lost` |
| `rpc_send_recv_shard` | 1628 | — | — | — | `metrics.c mine / refused` |
| `rpc_send_recv_owner` | 1640 | — | — | — | — |
| `rpc_send_recv_owner_avoid` | 1653 | — | — | — | — |
| `rpc_send_recv_admitted` | 1665 | — | — | — | — |
| `efs_client_rpc_lookup_path` | 1683 | — | — | — | — |
| `vic_slot` | 1722 | — | — | — | — |
| `efs_client_victim_known` | 1753 | `g_vic.epoch`, `g_vic.gen`, `g_vic.ino`, `g_vic.nlink`, `g_vic.rev`, `g_vic.size`, `g_vic_epoch` | — | `g_vic_mu` | — |
| `efs_client_victim_lookup` | 1775 | `g_client.export_id` | — | — | — |
| `getattr_exhausted` | 1797 | — | — | — | — |
| `efs_client_rpc_lookup_parent` | 1803 | — | — | — | `efs_client_row_uncached` |
| `efs_client_lookup_note` | 1851 | — | — | — | — |
| `efs_client_rpc_lookup` | 1856 | — | — | — | — |
| `efs_client_rpc_create` | 1983 | — | — | — | — |
| `efs_client_rpc_symlink` | 1992 | — | — | — | — |
| `create_request_revocation` | 2103 | — | — | — | — |
| `efs_client_create_resume` | 2115 | — | — | — | — |
| `efs_k372_log_known` | 2137 | `stderr` | — | — | — |
| `efs_client_create_abandon` | 2151 | `stderr` | — | — | `network.c net_deadline_ms` |
| `efs_client_create_reset` | 2217 | — | — | — | — |
| `efs_client_create_drop` | 2224 | — | — | — | — |
| `efs_client_create_cancel` | 2229 | — | — | — | — |
| `efs_client_rpc_getattr` | 2237 | — | — | — | `efs_client_row_uncached` |
| `efs_client_rpc_getattr_permissions` | 2264 | — | — | — | — |
| `getattr_route_key` | 2284 | — | — | — | — |
| `getattr_route` | 2294 | `g_client.node_count`, `g_read_routes` | — | `g_read_routes.mu` | — |
| `efs_client_rpc_getattr_send` | 2303 | `g_client.export_id` | — | — | — |
| `efs_client_rpc_readlink` | 2362 | — | — | — | — |
| `efs_client_rpc_append_holders` | 2383 | — | — | — | — |
| `efs_client_rpc_readdir_cur` | 2403 | `g_client.node_count` | — | — | `network.c net_deadline_ms` |
| `efs_client_rpc_writer_view` | 2545 | — | — | — | `network.c net_deadline_ms` |
| `rpc_writer_retry_pause` | 2616 | — | — | — | `network.c net_deadline_ms` |
| `efs_client_retry_pause` | 2635 | — | — | — | — |
| `rpc_mkfs_exchange` | 2647 | — | — | — | — |
| `session_command_reply` | 2659 | — | — | — | `efs_client_session_stop`, `network.c net_deadline_ms`, `progress.c t_scope` |
| `efs_client_rpc_identity_revoked` | 2743 | — | — | — | — |
| `publication_session_command` | 2762 | — | — | — | — |
| `lease_command_be` | 2765 | — | — | — | — |
| `efs_client_rpc_lease_edge` | 2771 | — | — | — | — |
| `efs_client_session_fenced` | 2821 | `g_client.session_fenced` | — | — | — |
| `session_owner_view` | 2835 | — | — | — | — |
| `efs_client_session_start` | 2910 | `g_client.session_started` | — | `session_start_mu` | `network.c net_deadline_ms` |
| `efs_client_session_check` | 2932 | `g_client.session_started` | — | — | — |
| `admission_verdict` | 2943 | — | — | — | — |
| `efs_client_rpc_publication_session` | 2952 | — | — | — | — |
| `efs_client_busy_retry_note` | 3057 | — | — | — | `t_busy_retry` |
| `efs_client_busy_retry_take` | 3058 | — | — | — | `t_busy_retry` |
| `fault_count_take` | 3063 | `process environment` | — | `local mu` | — |
| `wait_request_complete` | 3139 | — | — | — | — |
| `efs_client_wait_resume` | 3145 | — | — | — | `network.c net_deadline_ms` |
| `efs_client_wait_cancel` | 3162 | — | — | — | — |
| `efs_client_wait_reset` | 3173 | — | — | — | — |
| `efs_client_lease_resume` | 3250 | `process environment`, `stderr` | — | — | — |
| `efs_client_lease_reset` | 3291 | — | — | — | — |
| `rpc_put_ticket` | 3303 | `local tag`, `stderr` | — | — | `network.c net_deadline_ms`, `progress.c t_scope` |
| `efs_client_rpc_put_ticket` | 3411 | — | — | — | — |
| `efs_client_rpc_put_ticket_settle` | 3417 | — | — | — | — |
| `efs_client_rpc_put_ticket_reject` | 3424 | — | — | — | — |
| `efs_client_rpc_put_ticket_batch` | 3430 | — | — | — | — |
| `efs_client_rpc_degraded_mark` | 3438 | `stderr` | — | — | `progress.c t_scope` |
| `efs_client_rpc_publication` | 3504 | — | — | — | `network.c net_deadline_ms` |
| `efs_client_rpc_lane_writer_view` | 3585 | — | — | — | `network.c net_deadline_ms` |
| `efs_client_rpc_lane_bootstrap` | 3655 | — | — | — | `network.c net_deadline_ms` |
| `efs_client_rpc_writer_admission_view` | 3723 | — | — | — | `network.c net_deadline_ms` |
| `efs_client_rpc_getchunks_fileid` | 3749 | — | — | — | `network.c net_deadline_ms`, `progress.c t_scope` |
| `efs_client_rpc_object_live` | 3888 | `g_client.export_id` | — | — | — |
| `efs_client_rpc_getchunks` | 3919 | — | — | — | — |
| `efs_client_rpc_setattr` | 4028 | — | — | — | `efs_client_metadata_seq`, `progress.c t_scope`, `rpc_tl_busy_to_caller` |
| `efs_client_rpc_append_abandon` | 4298 | — | — | — | — |
| `efs_client_rpc_append_fence` | 4307 | — | — | — | — |
| `efs_client_rpc_append_probe` | 4317 | — | — | — | — |
| `efs_client_rpc_hold` | 4323 | `g_client.flock_token` | — | — | — |
| `efs_client_wait_submit_rpc` | 4345 | — | — | — | `network.c net_deadline_ms` |
| `efs_client_wait_interrupt` | 4387 | — | — | — | — |
| `efs_client_rpc_flock` | 4394 | — | — | — | — |
| `efs_client_rpc_flock_range` | 4400 | — | — | — | — |
| `efs_client_rpc_flock_ordered` | 4409 | — | — | — | — |
| `efs_client_rpc_set_deadline_ms` | 4523 | — | — | — | `network.c net_deadline_ms` |
| `efs_client_rpc_deadline_ms` | 4528 | — | — | — | `network.c net_deadline_ms` |
| `rpc_past_deadline` | 4533 | — | — | — | `network.c net_deadline_ms` |
| `efs_client_rpc_past_deadline` | 4546 | — | — | — | `network.c net_deadline_ms` |
| `efs_client_rpc_too_late` | 4551 | — | — | — | `network.c net_deadline_ms` |
| `rpc_send_recv_dual_once` | 4565 | `stderr` | — | — | `network.c net_deadline_ms`, `progress.c t_scope`, `rpc_tl_answer_nid`, `rpc_tl_answer_status`, `rpc_tl_avoid`, `rpc_tl_lost`, `rpc_tl_sent` |
| `rpc_send_recv_dual` | 4771 | — | — | — | — |
| `efs_client_rpc_last_sent` | 4780 | — | — | — | `rpc_tl_sent` |
| `efs_client_rpc_last_answer` | 4786 | — | — | — | `rpc_tl_answer_nid`, `rpc_tl_answer_status` |
| `rpc_report_receipt_query` | 4803 | `g_client.export_id` | — | — | `network.c net_deadline_ms` |
| `report_rc_transient` | 4864 | — | — | — | — |
| `efs_client_rpc_report_resolve` | 4873 | `g_client.node_count`, `stderr` | — | — | `efs_capture_shared_report`, `efs_last_unknown_report`, `network.c net_deadline_ms`, `progress.c t_scope`, `rpc_tl_avoid`, `rpc_tl_sent` |
| `report_fault_omit_size` | 5048 | `process environment` | — | — | — |
| `efs_client_rpc_report_dirty_raft` | 5061 | — | — | — | — |
| `efs_client_rpc_report_dirty_pub` | 5071 | — | — | — | `network.c net_deadline_ms`, `rpc_tl_lost`, `rpc_tl_sent` |
| `efs_client_rpc_xattr` | 5190 | — | — | — | — |
| `query_snapshot_rpc` | 5255 | — | — | — | `network.c net_deadline_ms` |
| `efs_client_rpc_query_snapshot` | 5320 | — | — | — | — |
| `efs_client_rpc_query_snapshot_v4_at` | 5328 | — | — | — | — |
| `session_revoke_submit` | 5340 | — | — | — | `network.c net_deadline_ms` |
| `delegation_query` | 5455 | — | — | — | `network.c net_deadline_ms` |
| `efs_client_delegation_view` | 5537 | — | — | — | — |
| `efs_client_delegation_next` | 5557 | — | — | — | — |
| `efs_client_delegation_read_attrs` | 5569 | — | — | — | — |
| `delegation_submit` | 5584 | — | — | — | — |
| `efs_client_delegation_apply` | 5611 | — | — | — | — |
| `efs_client_delegation_report_quota` | 5617 | — | — | — | — |
| `session_revoke_progress` | 5652 | — | — | — | — |
| `efs_client_session_end_reason` | 5661 | `g_session_end_reason` | — | — | — |
| `collect_mono_ms` | 5696 | — | — | — | — |
| `collect_next_delay` | 5754 | — | — | — | — |
