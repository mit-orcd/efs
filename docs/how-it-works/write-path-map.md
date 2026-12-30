# Write path map: `src/client/write.c`

Concern map of `src/client/write.c`. Each function of the file is listed under exactly one concern; `scripts/check_concern_map.py` (run by `make docs-check`) fails when a function is missing, unknown or in two concerns. There are no line numbers here: find a function with `grep -n "^static.* <name>(" src/client/write.c`. For a defect, read the Logs line first, then open the concern.

Mutexes in this file: `g_client.lock` (table), `g_client.idx_mu`, `g_client.dirty_mu`, `g_client.meta_flush_mu` (all declared in `client_internal.h`), `g_dcache.shard[]` (`dcache_mu`), `g_dcache.shard_io[]` (`dcache_io_mu`), `g_dcache_pin_mu`, `g_putid_mu`, `g_dgobj_mu`, `g_unit_mu`, `g_wb_error_mu`, `g_reclaim.mu`, `g_put_sh[].mu`, `g_put_init`. The order is in the last section.

## PUT pool and write entry

Does: Both write APIs run `write_chunks_no_replicate`, which sends bounded batches through the PUT pool. `chunk_put_worker` first accepts its range into the retained cache body, then detaches an ordered snapshot and uses the ordinary flush PUT/completion path. Another flusher may already own the accepted bytes. Cache refusal returns an error without an unordered direct PUT. The flush pipe is the pool's other caller.

State: `g_put_sh[]` (per-worker FIFO of `chunk_put_job`, each with its own `mu`/`cv`); `g_put_pool` (thread ids, `ready`, `shutdown`, `rr`) started once under `g_put_init`.

Entry points: `efs_client_write`, `efs_client_write_no_replicate`. Also called from other files: `efs_client_write` `efs_client_write_no_replicate` `put_pool_run`

Functions: `put_pool_complete` `put_pool_thread` `put_pool_ensure` `put_shard_has_room` `put_pool_submit` `put_pool_start` `put_pool_done` `put_pool_run` `chunk_put_worker` `write_chunks_no_replicate` `client_write_run` `efs_client_write` `efs_client_write_no_replicate` `put_pool_pick` `steal_and_put`

Logs: none of its own; failures surface as the return code of the write.

Tests: `tests/test_put_pool_budget.py` `tests/test_k88_chunk_hints.c` `tests/test_create_credentials.py` `tests/test_client_memory.py` `tests/test_k88_chunk_hints_live.py`

## Dcache core

Does: A fixed table of 65536 slots in 64 shards holds the assembled chunk bodies (`struct dcache_ent`: data, dirty ranges, base generation, snapshot and object sequence, pin flag). This concern owns slot lookup, the per-shard dirty lists and slot index bitmaps, the snapshot sequence counter, the trace switch and the per-inode pin table that keeps a staged row from being evicted while a dirty body exists.

State: `g_dcache` (`shard[]` via `dcache_mu`, `shard_io[]` via `dcache_io_mu`, `e[]`, `dirty_head[]`, `pressure_slots` and `chain_slots` under the slot's shard lock, `dirty_bytes` atomic); `g_dcache_seq` atomic; `g_dcache_pin_keys`/`counts`/`mask`/`count` under `g_dcache_pin_mu`; `g_dcache_once`.

Entry points: `efs_dcache_init`, `efs_dcache_ino_pinned`, `efs_dcache_trace_on`. Also called from other files: `efs_dcache_init` `efs_dcache_ino_pinned` `efs_dcache_trace_on` `now_ns`

Functions: `now_ns` `dcache_since_reset` `dcache_seq_next` `efs_client_seq_next` `dcache_seq_now` `dcache_trace_on` `efs_dcache_trace_on` `dcache_trace_ranges` `dcache_pin_ensure` `dcache_pin_add` `dcache_pin_release` `efs_dcache_ino_pinned` `dcache_note_dirty_bytes` `dcache_init` `dcache_ensure` `efs_dcache_init` `dcache_slot` `dcache_mu` `dcache_io_mu` `dcache_index_set` `dcache_dirty_link` `dcache_dirty_unlink` `dcache_set_dirty` `dcache_find` `dcache_metadata_idle` `dcache_chain_reuse` `dcache_find_meta` `dcache_keep_on_drop` `dcache_typed_admission_idle` `idx_mu_not_mine` `dcache_uncount_extra` `dcache_drop_held`, `dcache_drop_locked` `dcache_apply_init`

Logs: `EFS_DCACHE_TRACE=1` prints one `dcache ino= ci=` line per slot transition (`dcache_trace_ranges`); `client: sparse metadata small-page hint unavailable`.

Tests: `tests/test_client_memory.py` `tests/test_writer_fence_merge.py` `tests/test_fold_observation.py` `tests/test_load_merge_race.py` `tests/test_k38_stale_span_replay.py`

## Dcache store and read

Does: Writes land here: a write is merged into the slot body (`dcache_add_range`, `dcache_patch*`, `dcache_store*`, sparse variants for slots without a base, full-chunk store), the slot gives up buffer budget when asked (`efs_dcache_yield_extra`), and reads copy or overlay the dirty body (`efs_dcache_copy*`, `efs_dcache_overlay*`). Fetched images are installed and folded by `dcache_install_image` and `dcache_fetch_merge_base`; `chunk_obs_*` decide whether a fetched chunk row has live spans or is masked by a truncate.

State: slot fields of `g_dcache.e[]` under the slot's `dcache_mu`; the local chunk map is read under `g_client.idx_mu`, taken outside the slot lock (never under it).

Entry points: `efs_dcache_try_patch`, `efs_dcache_store_full_owned`, `efs_dcache_admit_lane_write`, `efs_dcache_write_lane`, `efs_dcache_copy`, `efs_dcache_overlay`, `efs_dcache_drop_if_clean`, `efs_dcache_has`, `efs_dcache_get`. Also called from other files: `dcache_image_current` `dcache_note_size` `efs_dcache_admit_lane_write` `efs_dcache_bind_writer` `efs_dcache_copy` `efs_dcache_copy_kept` `efs_dcache_copy_unpub` `efs_dcache_drop_if_clean` `efs_dcache_get` `efs_dcache_has` `efs_dcache_overlay` `efs_dcache_overlay_lane` `efs_dcache_retire_clipped` `efs_dcache_store_full_owned` `efs_dcache_trim_metadata` `efs_dcache_try_patch` `efs_dcache_write_lane` `efs_dcache_yield_extra`

Fresh read authority: every partial image is rebuilt on a fresh read of its chunk row (`dcache_fetch_merge_base`), because the object generation alone cannot validate the bytes: a truncate fence can mask the same object without changing its identity. A failed read keeps the dirty snapshot.

Functions: `chunk_obs_has_live_spans` `chunk_obs_masked` `efs_dcache_trim_metadata` `dcache_full_overwrite` `efs_dcache_has` `efs_dcache_get` `dcache_range_covered` `dcache_unpublished` `dcache_written_end` `efs_client_ino_written_end` `dcache_image_current` `dcache_look` `efs_dcache_copy` `efs_dcache_probe_mark` `efs_dcache_copy_kept` `efs_dcache_copy_unpub` `efs_dcache_overlay` `efs_dcache_own_aside` `efs_dcache_aside_paint` `efs_dcache_overlay_lane` `efs_dcache_retire_clipped` `efs_dcache_bind_writer` `efs_dcache_write_lane` `efs_dcache_drop_if_clean` `dcache_store_owned_locked` `dcache_merge_owned` `dcache_add_range` `dcache_run` `dcache_own_mark` `dcache_one_run` `dcache_overlay_own` `dcache_own_new` `dcache_own_unused` `dcache_own_drop` `dcache_own_give` `dcache_lazy_open` `dcache_lazy_takes` `dcache_lazy_settle` `dcache_patch_full` `dcache_patch` `base_step_begin` `base_step_end` `dcache_load_and_patch` `dcache_note_unreserved` `dcache_note_size` `dcache_store_full_chunk` `dcache_store_full_owned_run` `efs_dcache_store_full_owned` `dcache_try_patch_run` `efs_dcache_try_patch` `dcache_patch_sparse` `dcache_take` `dcache_account_extra` `efs_dcache_yield_extra` `efs_dcache_admit_lane_write` `dcache_install_image` `dcache_body_to_rdcache` `dcache_img_to_rdcache` `dcache_fetch_merge_base` `span_of` `efs_dcache_bind_writer_run` `efs_dcache_write_lane_run` `efs_dcache_admit_lane_write_run` `shared_call_locked` `efs_dcache_shared_write_begin` `efs_dcache_shared_write_end` `shared_take_back_chunk` `efs_dcache_taken_back_pending` `efs_dcache_take_back`

Logs: none.

Tests: `tests/test_client_memory.py` `tests/test_write_acceptance_gate.py` `tests/test_load_merge_race.py` `tests/test_k38_stale_span_replay.py` `tests/test_writer_fence_merge.py`

## Flush pipeline

Does: Turns dirty bodies into PUTs. `dcache_steal_dirty*` copies a slot out under the slot locks (taking `shard_io` first), `dcache_put_now*` assembles and sends the chunk and records the object, `dcache_flush_slot*`/`dcache_flush_ino_pass` walk an inode's dirty chunks, and `flush_pipe_*` keep up to 64 (`EFS_WRITE_PIPELINE`) PUTs of one flush in flight, refilling slots as they complete once a flush has more than that (K257). `efs_dcache_flush_ino` is what fsync, close and the REPORT driver call. Its first round for `close()`, `fsync()` and an `O_SYNC` `write()` (K171 rule B, D80: `dcache_flush_owned_pass`) covers the entry set only: an unsent chunk is taken as an owned copy, one in another flusher's upload is waited for at that snapshot alone (`dcache_own_look`) and copied only if it did not record, and an owned upload is dropped only for a newer object already in the export table (`dcache_table_stamp`, `dcache_newest_stored`), not for a newer take; for every other caller (`dcache_flush_ino_devel`) it is a pass, the wait for the inode's PUT windows, and a pass; then (K249) every chunk of the entry set (`dcache_flush_capture`: dirty or in a window when the call began) whose PUT failed since, by any flusher, is sent again (`dcache_flush_ci`) or waited for in the other flusher's window and looked at again, until a snapshot taken since the call began is stored (`dcache_landed_seq`). The set and its failures are a flush record of `put_window.c`; every failure exit of a flusher calls `put_win_failed` before its window closes.

State: `flush_pipe` locals only; slot state under `dcache_io_mu` then `dcache_mu`. `g_dcache.dirty_bytes` atomic.

Entry points: `efs_dcache_flush_ino`, `efs_dcache_flush_pressure_ino`, `efs_dcache_flush_all`, `efs_dcache_drain_pending`, `efs_dcache_discard_dirty`, `efs_dcache_pending_records`, `efs_dcache_pressure_ino`, `efs_dcache_puts_done`. Also called from other files: `dcache_flush_ino_pass` `dcache_put_now` `dcache_steal_dirty` `efs_dcache_discard_dirty` `efs_dcache_drain_pending` `efs_dcache_flush_all` `efs_dcache_flush_ino` `efs_dcache_flush_pressure_ino` `efs_dcache_pending_records` `efs_dcache_pressure_ino` `efs_dcache_puts_done`

Functions: `u1_fault_hold` `efs_fault_delegation_hold` `efs_fault_write_hold` `u1_fault_patch_refused` `dcache_snapshot_done_locked` `dcache_snapshot_done` `dcache_snapshot_superseded` `dcache_table_stamp` `dcache_newest_stored` `dcache_own_look` `dcache_flush_owned_pass` `dcache_snapshot_committed_after` `efs_dcache_puts_done` `dcache_body_first_put` `dcache_put_now` `dcache_put_now_budgeted` `efs_dcache_pressure_ino` `dcache_cut_at_lost` `dcache_give_up_at_stop` `dcache_stop_refuses` `dcache_steal_dirty_budgeted` `dcache_steal_dirty` `dcache_flush_keep` `dcache_retire_gone` `dcache_flush_complete` `flush_pipe_init` `flush_pipe_unsent` `flush_pipe_retire` `flush_pipe_start` `flush_pipe_reap` `flush_pipe_drain` `flush_pipe_add` `dcache_log_discard` `efs_dcache_pending_records` `dcache_flush_slot_inner_budgeted` `dcache_flush_slot_inner` `dcache_flush_slot` `dcache_flush_all_slots` `cmp_u32` `dcache_dirty_cis_of` `dcache_flush_ino_pass` `efs_dcache_flush_pressure_ino` `dcache_flush_ino_devel` `dcache_landed_seq` `dcache_flush_capture` `dcache_flush_ci` `efs_dcache_flush_ino` `cmp_ino` `efs_dcache_drain_pending` `efs_dcache_discard_dirty` `efs_dcache_flush_all` `dcache_retire_rejected` `dcache_truncate_unread_ent` `dcache_truncate_skips` `efs_dcache_truncate_scope` `efs_dcache_truncate_unread`

Logs: `dcache-flush-fail ino= stage=put|put-window|put-retry` (put-retry: a further round's bound passed with a failed chunk left, BUSY), `dcache-inode-gone` (record a write-back error and drop the bytes), `force-discard`.

Tests: `tests/test_pressure_cohort.py` `tests/test_client_memory.py` `tests/test_writer_fence_merge.py` `tests/test_fold_observation.py` `tests/test_stop_dirty_drain.py` `tests/test_flush_foreign_put_fail.py`

## PUT window

Does: Counts, per inode, the PUTs that have already marked a slot clean but not yet recorded the chunk in a dirty set. During that gap a REPORT snapshot sees nothing dirty. The flusher waits for the inode's windows to close (`put_win_wait`: in a wait scope until the windows open at entry stop closing and advancing for `EFS_WAIT_B_MS`, K171; without one 8 s or the RPC deadline) and `read()` waits, in `put_win_wait_ci_mark`, for the windows of a chunk the cache cannot serve, so a stolen body is never read as a hole. K249: a flush of fsync()/close() keeps a record here while it runs (`put_win_flush_*`: its entry set, O(1) membership, and the chunks of it whose PUT failed, from `put_win_failed`), and waits for one chunk's windows open at its look (`put_win_wait_ci_open`). A window carries its PUT's snapshot sequence; `dcache_put_now` marks it once the PUT returned OK (`put_win_marked`), and a stored chunk's flush waits only for the window of the PUT that stored it to be marked (`put_win_wait_marked`). Owned by `src/client/put_window.c` behind [`put_window.h`](../../src/client/put_window.h), which carries the contract; `write.c` calls `put_win_open`, `put_win_close`, `put_win_busy` and `put_win_wait` and never reads the state. What bounds the PUT itself (deadline, retries, quorum, completion) is in [put-lifecycle.md](put-lifecycle.md).

State: the list of open windows (inode, chunk, opening order, watch of the opener's wait record) and the list of flush records (`put_win_flushes`, each on its flush's stack) under `put_win_mu`/`put_win_cv` (all private to `put_window.c`); `put_win_total` atomic (lock-free fast path for readers).

Entry points: `put_win_open` `put_win_close` `put_win_busy` `put_win_wait` `put_win_failed` `put_win_flush_begin` `put_win_flush_add` `put_win_flush_add_windows` `put_win_flush_captured` `put_win_flush_next` `put_win_flush_again` `put_win_flush_done` `put_win_flush_end` `put_win_wait_ci_open` `put_win_wait_ci` `put_win_marked` `put_win_wait_marked` `put_win_own_scope` `put_win_own_restore` `put_win_owning` `put_win_is_owned` `put_win_flush_keys` (header `put_window.h`).

Functions: `put_win_own_scope` `put_win_own_restore` `put_win_owning` `put_win_is_owned` `put_win_flush_keys` `put_win_open` `put_win_close` `put_win_busy` `put_win_look_locked` `put_win_wait_range` `put_win_wait` `put_win_mark` `put_win_wait_ci_mark` `put_win_bucket` `put_win_opened_since` `put_win_open_in` `put_win_wait_ci_open` `put_win_wait_ci` `put_win_marked` `put_win_wait_marked` `put_win_flush_alloc` `put_win_flush_hash` `put_win_flush_find` `put_win_flush_slot` `put_win_flush_add_locked` `put_win_flush_queue_locked` `put_win_flush_begin` `put_win_flush_add` `put_win_flush_add_windows` `put_win_flush_captured` `put_win_flush_end` `put_win_flush_next` `put_win_flush_again` `put_win_flush_done` `put_win_failed`

Logs: none.

Tests: `tests/test_put_window_interface.c` `tests/test_put_window_callers.py` `tests/test_put_window_deadline.py` `tests/test_writer_fence_merge.py` `tests/test_read_failure_admission.py` `tests/test_read_refs_window.py` `tests/test_client_memory.py` `tests/test_put_window_chunk.py`

## Dcache publication hand-off

Does: The writer-state (D25) side of publication: snapshot a lane of the body, begin and finish a publication, report the result and consume it. These calls move a slot between 'accepted', 'sent' and 'published' for epoch-owned writers.

State: slot and `efs_writer_state` fields under the slot's `dcache_mu`; no file-scope state.

Entry points: `efs_dcache_snapshot_lane`, `efs_dcache_snapshot_publication`, `efs_dcache_begin_publication`, `efs_dcache_finish_publication`, `efs_dcache_publication_report`, `efs_dcache_complete_publication`, `efs_dcache_publication_request`, `efs_dcache_consume_publication`, `efs_dcache_publication_result`. Also called from other files: `efs_dcache_begin_publication` `efs_dcache_complete_publication` `efs_dcache_consume_publication` `efs_dcache_finish_publication` `efs_dcache_publication_report` `efs_dcache_publication_request` `efs_dcache_publication_request_ticketed` `efs_dcache_publication_result` `efs_dcache_snapshot_lane` `efs_dcache_snapshot_publication`

Functions: `dcache_snapshot_lane` `efs_dcache_snapshot_lane` `efs_dcache_snapshot_publication` `efs_dcache_begin_publication` `efs_dcache_finish_publication` `efs_dcache_publication_report` `efs_dcache_complete_publication` `efs_dcache_publication_request_ticketed` `efs_dcache_publication_request` `efs_dcache_consume_publication` `efs_dcache_publication_result` `efs_client_last_report_sequence` `efs_client_shared_snapshot_matches`

Logs: none.

Tests: `tests/test_client_memory.py` `tests/test_publication_writeback.py`

## Reclaim

Does: Background drain once dirty bytes cross the limit: writers only kick (`efs_dcache_maybe_reclaim`); up to 16 workers (`dcache_reclaim_main`) sweep slots round-robin until the dirty total is under the low-water mark, and park after an empty sweep. A whole chunk claimed and not stored (its take or PUT failed) keeps its count in `owed`; each PUT a sweep stores gives one back, never after a refusal as full.

State: `g_reclaim` (`mu`, `cv`, `cursor`, `lim`, `kicks`, `empty_kicks`, `complete`, `owed`, `waiters`, `active`, `shutdown`) under `g_reclaim.mu`; `g_reclaim_once`.

Entry points: `efs_dcache_maybe_reclaim`, `efs_dcache_reclaim_stop`.

Functions: `dcache_reclaim_limit` `reclaim_now_ns` `dcache_reclaim_main` `reclaim_kick` `reclaim_retired` `dcache_reclaim_start` `dcache_kick_complete` `efs_dcache_maybe_reclaim` `efs_dcache_reclaim_stop`

Logs: none.

Tests: `tests/test_client_memory.py`

## Fragment PUT send

Does: Encodes a chunk into fragments, hashes them and sends them to the stripe members in parallel (`put_fragments_parallel_once` sends and polls, `put_fragments_parallel_run` retries, re-places on full or unreachable members and decides the verdict). `efs_client_put_fragments_parallel` is the public wrapper.

State: no file-scope state; per-call buffers.

Entry points: `efs_client_put_fragments_parallel`. Also called from other files: `data_chunk_size` `efs_client_put_fragments_parallel` `frag_ptrs`

Functions: `data_chunk_size` `put_attempt_futile` `put_early_exit_note` `put_fragments_parallel_once` `put_fragments_parallel_run` `put_fragments_parallel_body` `efs_client_put_fragments_parallel` `hash_write_fragments`

Logs: `put-attempt`, `put_fragments ... only N/M peers live`, `... EC needs 3 distinct nodes`, `... member(s) ... unreachable/refused; placing again`, `put quota backpressure`, `put ino= ci= seq= rc=`.

Tests: `tests/test_put_retry_budget.py` `tests/test_get_integrity.py` `tests/test_wb_runtime.py` `tests/test_fold_observation.py` `tests/test_fence_read.py`

## PUT replies and degraded acknowledgements

Does: Reads each member's PUT reply, maps the replies to one verdict (`put_drain_verdict`: STALE, QUOTA, ack count, BUSY past the deadline, NET, NO_QUORUM) and keeps the table of objects that two of three members acknowledged, so REPORT can mark the stripe degraded (`EFS_CHUNK_REC_F_MISSING`). Keeps what each member last said about being full (K176, `put_full.h`): a refusal as full is resent until that verdict is final or the call ends, and ends as QUOTA (`ENOSPC`). Once no stripe can be placed for good, one `write()` at a time and one per 50 ms drains and so asks; the others get `ENOSPC` from the remembered answers without sending (`EIO` on a fenced session).

State: `g_dgobj`, `g_dgobj_mask`/`live`/`used` under `g_dgobj_mu`; a fault-build collision injector with its own static mutex; `g_put_full` (per member), `g_put_full_ask` under `g_put_full_mu`, `g_put_full_latest` (atomic).

Entry points: `efs_client_degraded_flags`, `efs_client_degraded_drop`, `efs_client_degraded_pending`, `efs_client_put_cluster_full`.

Functions: `put_full_wait_ms` `put_full_mark` `put_full_say` `put_full_accepted` `put_full_refused` `put_full_slots_final` `put_full_member` `put_full_no_stripe` `put_full_cluster` `efs_client_put_cluster_full` `put_full_stored` `efs_client_put_refused` `efs_client_put_full_since` `efs_client_put_full_ask` `efs_client_put_full_asked` `put_reply_fault` `put_recv_reply` `dgobj_hash` `dgobj_find` `dgobj_rehash` `dgobj_note` `efs_client_degraded_flags` `efs_client_degraded_drop` `efs_client_degraded_pending` `degraded_ack_log` `put_drain_verdict` `put_reply_pollfds` `degraded_why` `degraded_record`

Logs: `put-reply fault` (fault builds), `put_fragments ... degraded acknowledgement`, `put_fragments: N more degraded acknowledgements` (capped at 100/s).

Tests: `tests/test_put_retry_budget.py` `tests/test_w155_report_resolve.py` `tests/test_report_frame_boundary.py` `tests/test_put_reply_deadline.py` `tests/test_publication_rpc.py`

## Node notes and rerouting

Does: Per-member marks used when placing a stripe: full (`PUT_FULL_MARK_MS` after a QUOTA refusal), away (`PUT_AWAY_MARK_MS` after a failed write; an acknowledged fragment clears it) and the spare re-probe interval. `reroute_untried_fragments` re-places fragments on a spare when a member did not answer.

State: `g_node_full_until_ms[]`, `g_node_away_until_ms[]`, `g_node_spare_probe_ms[]`, all accessed with relaxed atomics, no mutex.

Entry points: none outside the file. Also called from other files: `spare_reprobe`

Functions: `node_note_full` `node_is_full` `node_note_away` `node_note_back` `node_is_away` `spare_reprobe` `reroute_untried_fragments` `put_quota_has_spares`

Logs: none.

Tests: `tests/test_put_retry_budget.py` `tests/test_k35_placement.py`

## PUT ids and ticket ledger

Does: Keeps one record per (ino, chunk) of the last PUT that is not yet published: object generation, placement, checksums, span, ticket (`put_seq`). REPORT is built from it, and it is dropped when a REPORT carrying it succeeds. `g_cbase` remembers the committed base per chunk.

State: `g_putid`, `g_putid_mask`/`live`/`used` and `g_cbase[]`, all under `g_putid_mu`.

Entry points: `efs_client_putid_owns`, `efs_client_put_referenced`, `efs_client_put_held`.

Functions: `putid_hash` `putid_find` `putid_rehash` `putid_insert_slot` `putid_note` `rec_ticket` `putid_fill` `efs_client_putid_owns` `putid_drop` `putid_drop_snapshot` `putid_miss_note` `report_fill_owned` `cbase_slot` `cbase_note` `cbase_apply` `cbase_reconcile` `cbase_hint` `efs_client_put_referenced` `efs_client_put_held`

Logs: `efs: putid table NOMEM`, `efs: report rec ... rejected unowned staging observation`.

Tests: `tests/test_k38_stale_span_replay.py` `tests/test_report_span_base.py` `tests/test_stale_recovery.py` `tests/test_report_orphan.py` `tests/test_k38_swept_hint_live.py`

## Dirty sets and mtime pins

Does: One `ino_dirty` record per inode holds the chunk marks and the size/mtime mark since the last REPORT. `efs_client_mark_chunk_dirty`/`mark_ino_dirty` add marks, `efs_client_ino_is_dirty` and `efs_client_ino_has_unpublished_data` read them, and the mtime pin table holds back a client-set mtime until the next write.

State: `g_idirty[]`, `g_idirty_n`, `mtime_pin[]`, `mtime_pin_n` under `g_client.dirty_mu`.

Entry points: `efs_client_mark_chunk_dirty`, `efs_client_mark_ino_dirty`, `efs_client_ino_is_dirty`, `efs_client_ino_has_unpublished_data`, `efs_client_mtime_pin`, `efs_client_mtime_unpin`, `efs_client_mtime_is_pinned`, `efs_client_dirty_sets_free`. Also called from other files: `efs_client_dirty_sets_free` `efs_client_ino_has_unpublished_data` `efs_client_ino_is_dirty` `efs_client_ino_is_dirty_locked` `efs_client_mark_chunk_dirty` `efs_client_mark_ino_dirty` `efs_client_mtime_is_pinned` `efs_client_mtime_pin` `efs_client_mtime_unpin`

Functions: `pack_dirty_chunk` `dirty_set_ensure` `dirty_set_put` `dirty_set_has` `idirty_find` `idirty_get` `idirty_free` `dirty_sets_clear` `efs_client_dirty_sets_free` `efs_client_ino_is_dirty` `efs_client_ino_is_dirty_locked` `efs_client_ino_has_unpublished_data` `efs_client_mtime_pin` `efs_client_mtime_unpin` `efs_client_mtime_is_pinned` `efs_client_mark_ino_dirty` `efs_client_mark_chunk_dirty`

Logs: `mtime-pin: table full`.

Tests: `tests/test_report_pressure.py` `tests/test_inode_pending_eof.py` `tests/test_pub_units.py` `tests/test_fold_observation.py` `tests/test_client_metadata_authority.py`

## Dirty snapshots

Does: A REPORT detaches an inode's marks into a `dirty_snap` and merges them back if the REPORT fails, so no mark is lost.

State: `struct dirty_snap` is local to the REPORT run; the records it takes from are under `g_client.dirty_mu`.

Entry points: none outside the file.

Functions: `dirty_snap_take_record` `dirty_snap_save_locked` `dirty_snap_free` `dirty_snap_remark_locked`

Logs: none.

Tests: `tests/test_report_pressure.py`

## REPORT admission and publication slots

Does: Bounds the REPORT workload: a request reserves records/bytes (`efs_client_report_admit`, default 8192 records, 16 MiB, 8000 ms wait) and an inode takes one of 64 publication slots (`pub_take_locked`) before its marks are detached; `write_accept_begin/end` stop a write from installing a body while its inode is being published; a write() admitted behind a give-up is refused with EIO inside its slot, while the error stands (`efs_wb_inode_stalled`; K459). All three waits are in order of arrival and end on events (K171): a held inode in `pub_get_locked`, a full slot table in `pub_room`, the record budget in `report_room`. A caller that waits for a held inode marks its holders (`pub_want_locked`): a background REPORT sends one receive bound at a time and, when a reply is lost and its slot is marked, gives the slot up (`report-yield`), its records still marked.

State: `pub_slots[]`, `pub_cv`, `pub_queue`, `pub_room`, `pub_held[]`, `pub_work[]`, `report_room`, `report_reserved`, `report_waits`, `report_timeouts`, `report_limit_*` under `g_client.dirty_mu`; `report_request_records` is thread-local. A background REPORT that finds every slot taken records its file (`pub_try_report_locked`, `pub_miss_locked`), and each slot release asks for one recorded file (`pub_ask_missed_locked`). A REPORT that fails records its files as it puts their marks back (`pub_fail_locked`), and each REPORT that applies asks for one of them, the next only when that one is done (`report_ask_failed`). Nobody else publishes an idle writer's landed chunks, so `report_idle_ask` queues a file's REPORT when a chunk of it has landed that no REPORT has taken (`arrived` on its dirty record) and no PUT window of it is open (`put_win_busy`). It runs after a landing (`report_landed_note`; for a windowed PUT the window is still open), after each window close, and when a REPORT leaves its slot through `report_release`, because a REPORT asked for while the slot was taken is dropped. A file's last upload therefore asks, not each one. The reclaim flush closes its window under the cache locks and queues the REPORT there without reading `arrived`. A chunk that no one flushes never lands and is not asked for.

Entry points: `efs_client_report_admit`, `efs_client_report_unreserve`, `efs_client_report_pressure_stats`. Also called from other files: `efs_client_report_admit` `efs_client_report_pressure_stats` `efs_client_report_unreserve` `report_landed_note`

Functions: `pub_slot_holds` `pub_want_locked` `pub_wanted` `pub_has_locked` `pub_full_locked` `pub_has_room` `pub_take_locked` `pub_unfollow_locked` `pub_moved_locked` `pub_free_locked` `pub_miss_locked` `pub_ask_missed_locked` `pub_fail_locked` `report_ask_failed` `pub_try_report_locked` `pub_release` `pub_behind_locked` `pub_holders_locked` `pub_enter_locked` `pub_get_locked` `pub_wait_end_ms` `pub_accepting` `report_fits` `report_drain_again` `write_accept_begin` `write_accept_end` `report_clock_ms` `report_pressure_locked` `efs_client_report_pressure_stats` `efs_client_report_admit` `efs_client_report_unreserve` `report_landed_note` `report_idle_ask` `report_release`

Logs: `report-pressure`, `report-admission timeout`, `report-landed`.

Tests: `tests/test_k171_report_wait.py` `tests/test_report_pressure.py` `tests/test_write_acceptance_gate.py` `tests/test_opid_admission.py` `tests/test_committed_directory_stage.py` `tests/test_create_errors.py`

## REPORT driver

Does: Sends the detached marks to the server as REPORT_CHUNKS: `report_dirty_ino_run` flushes the inode, builds chunk and inode records (the size a record claims is the largest end of this client's own written bytes among the file's records, `report_claim_sizes`; a file with neither such an end nor an owed one is held for a later REPORT, `report_hold_file`; a file whose records have no size record in the REPORT at all (no staged row, repair list full, GETATTR failed; one repair entry per file, `report_repair_add`) is held the same way, `report_hold_unsized`, unless the server answered NOT_FOUND (K231); beside it travels the owed end of a granted append that a STALE round left to claim, with the content epoch of the grant, `report_owed_claim`; K188, K194), sends them, handles STALE/BUSY rounds and the stuck bound (`report_streak_*`). A record claims no size past the cut, the lowest byte at or past the file's published size that this client accepted and this REPORT does not publish, and the records of chunks that start at or past it are held (`dcache_unpublished_from`; the lost byte is read before and again after that walk of the cache, so a discard beside the REPORT bounds its claim; K201, D70); an owed end passes the cut no more than the claim does. Where the cut is a given-up byte, the records past it are discarded, not held (`report_drop_chunk`); the records of a dead publication unit leave the REPORT before the cut and every member is discarded (`report_cut_units`). An applied REPORT raises the published size unless the file was cut since its claims were chosen. It retires its publication slot and exact acknowledged PUT identities. `report_dirty_ino_complete` owns bounded retry/completion and kicks asynchronous ticket settlement. A foreground call that ends in a refusal the members repeat for good discards those bytes before it returns -1 (`report_refused_end`, D86). `efs_client_drain_wait` is the unmount drain's wait: OK when nothing is dirty and no REPORT is in flight, AGAIN to run the next REPORT, BUSY after 30 s in which no file left the dirty set; `efs_client_shutdown_unstored` and `efs_client_shutdown_meta_unstored` are what the shutdown's last REPORT left (K190 piece C). See [PUT to REPORT ownership](put-report-transfer.md).

State: none at file scope (`report_streak` is per call); the table lock, directory lock and `g_client.idx_mu` are taken through `report_snapshot_lock` (a whole-set snapshot takes `idx_mu` per table read, `report_get_chunk` and `report_get_inode`), then `g_client.dirty_mu`.

Entry points: `efs_client_report_dirty`, `efs_client_report_dirty_ino`, `efs_client_report_pressure_ino`.

Functions: `efs_client_report_dirty` `report_fault_hold` `report_fault_hold_wait` `report_fault_withhold` `report_send_records` `report_retry_pause` `report_yields` `report_pubid_mint` `report_snapshot_lock` `report_snapshot_unlock` `report_get_chunk` `report_get_inode` `report_streak_cmp` `report_streak_find` `report_streak_same` `report_streak_note` `report_rec_lost_alone` `report_rec_stuck` `report_round_sig` `report_view_mix` `report_no_progress` `report_waits_on_epoch` `own_wait_expired` `report_snap_live` `report_applied` `report_owed_find` `report_owed_unlink` `efs_client_append_reserved` `efs_client_append_closed` `report_owed_keep` `report_owed_claim` `report_written_end` `report_hold_file` `report_ino_cmp` `report_hold_unsized` `report_repair_add` `cut_carried_cmp` `report_fault_give_up` `report_cut_files` `dcache_unpublished_at` `dcache_unpublished_from` `report_size_hash` `report_claim_sizes` `report_dirty_ino_run` `report_refused_end` `report_dirty_ino_complete` `report_unstored_locked` `efs_client_drain_wait` `efs_client_shutdown_unstored` `efs_client_shutdown_meta_unstored` `efs_client_report_dirty_ino` `efs_client_report_pressure_ino`

Logs: `report ino= ci=`, `report-irec`, `report-loop`, `report-stuck`, `report-slot-timeout`, `report-sync-fail ino= stage=`, `report-drop`, `fault-give-up` (fault build), `efs: report ino= has no written end for its dirty chunks`.

Tests: `tests/test_k38_report_bound.py` `tests/test_k122_report_loop.py` `tests/test_report_resolved_retry.py` `tests/test_k188_written_end.py` `tests/test_report_retry_eof.py` `tests/test_k171_held_unit_deadline.py` `tests/test_pressure_cohort.py` `tests/test_report_snapshot_locks.py` `tests/test_report_pressure.py` `tests/test_k201_ordered_size.py` `tests/test_k201_mounted.py`

## Stale replay

Does: When the server answers STALE, the chunk is re-pulled and this client's ranges are replayed onto the committed base (`dcache_replay_stale_ex*`, in parallel by `replay_fan_*`); `stale_*` decide which records to resend and `replay_span_without_body` handles a span whose body is gone. Before a whole body is stored again, `replay_unheard` reads the PUT ticket verdict of the image sent and not accepted (records that its REPORT was answered). A replay that ends BUSY prints one `replay-busy` line naming the step (`alloc`, `fetch`, `verdict`, `put`) through `replay_busy_step`.

State: slot fields under `shard_io` then `dcache_mu`; `replay_fan` has a per-run mutex.

Entry points: `report_replay_stale`, `dcache_replay_stale_ex`.

Functions: `stale_pair_cmp` `report_mono_ms` `replay_fan_thread` `replay_fan_run` `stale_sent_cmp` `span_refused` `stale_retry_owned` `stale_repull_replay` `report_replay_snapshot` `report_replay_stale` `replay_span_without_body` `replay_unheard` `replay_busy_step` `replay_seq_undo` `dcache_replay_stale_ex_budgeted` `dcache_replay_stale_ex`

Logs: `dcache ... stale-class`, `report-stale`, `report-replay`, `report-span-lost`, `dcache ... replay-span`, `dcache ... replay committed=`.

Tests: `tests/test_k38_stale_span_replay.py` `tests/test_stale_recovery.py` `tests/test_report_resolved_retry.py` `tests/test_replay_fan_budget.py` `tests/test_k38_report_bound.py`

## Publication units

Does: A unit is the closed interval of chunk indices one multi-chunk write touched, merged with older unpublished units it overlaps, so the whole write becomes visible in one REPORT. This concern also holds the per-chunk publication-cycle verdict (`dcache_cycle_verdict`: contention, stalled; judged under the newest file epoch a reply showed, `dcache_cycle_epoch`, so a truncate counts as movement on a row with no generation, K208), identity abandon and committed-object bookkeeping. A REPORT that held units back waits for the file's registered writers on their progress (`unit_wait_idle`), and a round that then applied nothing waits for a change (a PUT landing, a REPORT publishing a unit, a writer ending: `unit_wait_change`, K237) before it goes round again; while a one-file REPORT in a wait scope waits, its unit gate refuses writes that could hold a unit again (`efs_client_unit_gate_wait`; K171). A run of that REPORT may flag its gate (`unit_gate_cut`, for K201's cut), which then refuses every write ending past the floor until the REPORT ends. A unit with a given-up chunk is dead (`unit_kill`, K201): a write() is seen whole or not at all, so no REPORT carries it, every member is discarded and a lost byte is recorded at its first byte, not below the published size; a write that would join it publishes first until nothing of it is left (`unit_empty`, `unit_retire_dead`).

State: `g_units[]`, `g_unit_version`, `g_unit_writers`, `g_unit_writer_seq`, `g_unit_gates`, `g_unit_sleepers` under `g_unit_mu` and `g_unit_cv`; `unit_sort_recs` is thread-local.

Entry points: `efs_client_unit_begin`, `efs_client_unit_end`, `efs_client_unit_gate_wait`, `efs_client_unit_gate_end`, `efs_client_unit_wait_writers`.

Functions: `dcache_cycle_verdict` `dcache_cycle_epoch` `dcache_object_of` `dcache_note_committed` `dcache_identity_abandon` `dcache_given_up_drop` `report_units_shape` `report_retry_without_identity` `dcache_pending_of` `dcache_base_gen_of` `dcache_object_seq_of` `unit_find` `unit_range` `efs_client_unit_begin` `efs_client_unit_end` `unit_wait_idle` `unit_change_gen` `unit_wait_change` `unit_gated` `unit_wake` `unit_gate_raise` `unit_gate_cut` `unit_gate_drop_locked` `unit_gate_drop` `efs_client_unit_gate_wait` `efs_client_unit_gate_end` `efs_client_unit_wait_writers` `unit_chunk_state` `unit_ord_cmp` `unit_rec_find` `report_units_published` `report_units_remark` `report_drop_chunk` `report_drop_rest` `report_lost_end` `report_lost_ends` `report_size_cut` `dcache_forget_images` `efs_dcache_discards` `unit_empty` `unit_kill` `report_cut_units` `unit_retire_dead` `dcache_cycle_sent`

Logs: `publish-contention`, `publish-stalled` (records a write-back error).

Tests: `tests/test_pub_units.py` `tests/test_k171_unit_gate.py` `tests/test_k38_stale_span_replay.py` `tests/test_wb_runtime.py` `tests/test_stale_recovery.py` `tests/test_report_span_base.py`

## Export chunks

Does: Helpers over the local chunk map (`g_client.export`): does a chunk exist, copy its row, reserve rows, forget a row the server never saw.

State: `g_client.export` under `g_client.idx_mu`.

Entry points: none outside the file.

Functions: `export_chunk_exists` `export_chunk_copy` `export_reserve_chunks_locked` `export_forget_unreported`

Logs: none.

Tests: `tests/test_fold_observation.py` `tests/test_writer_fence_merge.py` `tests/test_k38_stale_span_replay.py` `tests/test_stale_recovery.py` `tests/test_span_selection.py`

## Meta flush batching

Does: The flush pool: `efs_client_note_meta_change` counts dirty operations and, past the threshold (or when an inode crossed the landed-PUT count), `meta_flush_enqueue` queues the inode (so does a landing in a file whose REPORT held records); `meta_flush_main` threads pop it and run the blocking REPORT off the FUSE worker threads. Duplicate kicks for one inode coalesce. While an admission waits for record room, drains are asked for by what leaves one something to do: a finished request, a landed PUT, a REPORT that applied records (after 10 ms) or kept them (after 100 ms), through `report_drain_again` or directly.

State: the queue and stop flag in `g_client` (`meta_flush_qn`, `meta_flush_stop`, `meta_flush_ready`) under `g_client.meta_flush_mu`/`meta_flush_cv`; `meta_dirty` and `meta_dirty_ops` under `g_client.dirty_mu`.

Entry points: `efs_client_enable_meta_batch`, `efs_client_stop_meta_flush`, `efs_client_note_meta_change`.

Functions: `meta_flush_queue` `meta_flush_enqueue_in` `meta_flush_enqueue` `meta_flush_main` `efs_client_enable_meta_batch` `efs_client_stop_meta_flush` `efs_client_note_meta_change`

Logs: none.

Tests: `tests/test_meta_flush_batch.py` `tests/test_flock_description_release.py` `tests/test_report_pressure.py` `tests/test_put_drain.py` `tests/test_write_acceptance_gate.py`

## Write-back error state

Does: Records a write-back error for an inode when its bytes could not be published (`wb_error_record_add`, from `report-stuck`, `dcache-inode-gone`, `publish-stalled`, `report-span-lost`); the error is reported once per open file description (`efs_wb_description_sync`) and cleared when a later publish succeeds (`wb_error_record_resolve`) or, for a record given up behind a recorded lost byte (`wb_error_given_up`), when this mount truncates to that byte or below (`efs_wb_loss_cleared`; K201), or when a REPORT of the file ends the byte itself (`report_lost_end`; K459): no write() of the file running and nothing left past the byte; then the size is cut to max(published, lost), the kernel's pages from there are invalidated (`ll_inval_cut`, asynchronous), and a loss nobody was told of is still reported once (`wb_loss_ended`). This is where a `close()` or `fsync()` gets its EIO.

State: `g_wb_errors[]` and every `wb_inode_error` under `g_wb_error_mu`.

Entry points: `efs_wb_description_open`, `efs_wb_description_close`, `efs_wb_description_sync`, `efs_wb_inode_stalled`.

Functions: `wb_error_get` `wb_stalled_moved` `wb_error_retire` `efs_wb_description_open` `efs_wb_description_close` `efs_wb_description_sync` `efs_wb_inode_stalled` `wb_error_record_add` `wb_error_record_lost` `wb_error_record_dropped` `wb_error_record_discarded` `efs_wb_error_forget` `wb_error_given_up` `efs_wb_loss_cleared` `wb_loss_ended` `wb_loss_settle` `wb_error_record_resolve`

Logs: none of its own.

Tests: `tests/test_k88_chunk_hints.c` `tests/test_wb_runtime.py` `tests/test_flock_description_release.py` `tests/test_k38_report_bound.py` `tests/test_client_memory.py`

## Lock order

Outer lock first. Only pairs held together in this file are listed; each is shown by one function.

1. `g_client.lock`, then the directory lock, then `g_client.idx_mu`, then `g_client.dirty_mu`: `report_dirty_ino_run` (`report_snapshot_lock`, then `dirty_mu`). A publication slot is waited for before either is taken.
2. `g_client.dirty_mu`, then `g_dcache_pin_mu`: `efs_client_ino_has_unpublished_data` (via `efs_dcache_ino_pinned`).
3. `dcache_io_mu` (`shard_io`), then `dcache_mu` (`shard`): `dcache_flush_slot_inner_budgeted`. Both are dropped before a fragment GET or PUT; `dcache_replay_stale_ex_budgeted` takes them in the same order.
4. `dcache_mu`, then `g_dcache_pin_mu`: `dcache_pin_add` and `dcache_pin_release` run with the slot lock held; nothing takes them in reverse.
5. `dcache_mu`, then the per-file epoch lock of `ops.c`: `dcache_identity_abandon` and `efs_dcache_discard_dirty` (K201), and `dcache_cut_at_lost` before every `PUT` of a cached body (K217; with `g_dcache_pin_mu` of item 4 where nothing is left); `g_unit_mu`, then the same lock: those two and `report_cut_units`; `g_wb_error_mu`, then the same lock: `wb_loss_settle`. The epoch lock takes none of the three.
6. `g_client.idx_mu` is never taken under `dcache_mu`: `efs_dcache_copy` and `efs_dcache_overlay` read the map entry (`export_chunk_copy`) before the slot lock for that reason.
7. `g_putid_mu` is released before `dcache_mu` is taken: `efs_client_put_referenced`.
8. `g_unit_mu`, then `g_putid_mu` or `dcache_mu`: `unit_chunk_state` (from `report_units_shape`, `unit_empty`), `dcache_identity_abandon` and `efs_dcache_discard_dirty`; none is taken in reverse. `g_unit_mu` is taken under the REPORT snapshot lock (`report_units_shape`, `dcache_identity_abandon`, `unit_gate_cut`) and under a slot's `dcache_io_mu` (`replay_span_without_body`); no holder of `g_unit_mu` takes either.
9. `put_win_mu` (a leaf in `put_window.c`; its operations take no other lock; `put_win_open` is called with `dcache_io_mu` then `dcache_mu` held, `put_win_close` with both held or with neither, `put_win_busy` and `put_win_failed` under any lock, see the lock text in `put_window.h`; `dcache_flush_slot_inner_budgeted` takes it, then `g_client.meta_flush_mu`, also a leaf, under both cache mutexes), `g_dgobj_mu`, `g_reclaim.mu` and the `g_put_sh[]` queue mutexes are taken alone: none of their functions takes a second mutex while holding one. `g_wb_error_mu` takes only the epoch lock (item 5).
10. `dcache_mu`, then `g_wb_error_mu`: `dcache_given_up_drop` (K217) and `report_drop_chunk` (K201) end a stalled entry's error under the slot lock; by item 9 nothing takes them in reverse.
11. `dcache_io_mu`, then the read-cache stripe mutex of `read.c`: `replay_span_without_body`, through `dcache_identity_abandon` and `dcache_given_up_drop` (`efs_rdcache_invalidate`). `dcache_io_mu` is taken only in this file.
12. The REPORT snapshot lock of item 1, then `dcache_mu`, `g_putid_mu` and the read-cache stripe mutex: the `report-stuck` give-up in `report_dirty_ino_run`, through the same two functions. `read.c` does not take `g_client.idx_mu` under a read-cache stripe (comment at `rdcache_map_gen`).
13. At a PUT's end `dcache_given_up_drop` (K217; from `dcache_snapshot_done`, or from `dcache_flush_slot_inner_budgeted` after it releases `dcache_mu` and `dcache_io_mu`) takes `dcache_mu` (with the mutexes of items 4 and 10, and the buffer pool's under it in `dcache_drop_locked`), and with that released, `g_putid_mu`, then `g_ledger.mu` of `put_ticket_owner.c` (`efs_client_put_done`), then a read-cache stripe. Its callers hold none of these and no cache lock. Release sites: `dcache_steal_dirty_budgeted`, `flush_pipe_add` and `dcache_flush_complete`, reached from `dcache_flush_ino_pass`, `dcache_reclaim_main` and `chunk_put_worker` (a PUT pool thread, whose `put_pool_run` waiter holds what its own caller holds); `dcache_flush_slot_inner_budgeted`, from `dcache_flush_all_slots` and `efs_dcache_maybe_reclaim`. The one outer lock found held by a caller is a file's append lock (the per-inode qlock of `append.c`, whose bucket mutex is a leaf held only to find the entry): `efs_append_flush_report_run` and the pressure flush (`append.c`), and `efs_dcache_maybe_reclaim` in an appending `write()` (`efs_fuse/write.c`), which may flush another file's chunk under it. No reverse order: `read.c`, `bufpool.c` and `put_ticket_owner.c` call no flush and take no append lock, and no `g_putid_mu` section takes a second lock. By reading and grep.

14. The dirty-chunk count (K224): `dcache_account_extra` takes the directory lock, then `g_client.idx_mu`, then `dcache_mu`. `dcache_uncount_extra` takes `idx_mu` after `dcache_drop_locked` released `dcache_mu`, so what a drop caller still holds is outside it: `dcache_io_mu` (`replay_span_without_body`) or a file's append lock. A per-file REPORT snapshot already holds `idx_mu` (`t_report_idx`); under any other direct hold a check build aborts (`idx_mu_not_mine`). A whole-set one holds every directory lock and takes `idx_mu` after them, in the order of item 1, for one table read at a time (`report_get_chunk`, `report_get_inode`) or for a count drop. No holder of `idx_mu` takes `dcache_io_mu` or an append lock. By reading and a textual scan.

The export's present count is an atomic add, but `efs_export_present_add` finds the row through the table, so it runs under `g_client.idx_mu` (K224, item 14).


## Prepared append admission

Does: Allocates and copies request bodies before reserving EOF. Admission pins
an exclusive publication slot and an empty unit; commit installs the prepared
bodies and the exact reserved extent without a post-reservation allocation.
Leave releases admission on reserve failure; free drops all prepared references.
Commit notes the append's end; a later `write()` that would grow the file past it
publishes the file first (`efs_client_append_ahead`, K273).

State: `efs_append_stage`, publication slot under `g_client.dirty_mu`, retained
unit and `prepared_refs` under `g_unit_mu`; commit uses the cache shard locks.

Entry points: the five stage operations called from the FUSE append path.

Functions: `efs_client_append_stage_alloc` `efs_client_append_stage_enter` `efs_client_append_stage_leave` `efs_client_append_stage_commit` `efs_client_append_stage_free` `efs_client_append_staged` `efs_client_append_ahead` `efs_client_append_granted` `efs_client_append_stored` `efs_client_give_back_claim` `efs_client_give_back_unclaim` `give_back_prepare` `efs_client_give_back_reject` `efs_client_give_back_drop` `efs_client_give_back_kept` `give_back_blocked` `wb_error_tell_next`

The give-back (D256): at the last release of a file, when the last store attempt was refused for room, the appended
bytes that did not fit are dropped (`efs_client_give_back_drop`) and the CLOSE asks the members to take the reservations
back. The publication slot is held over the drop.

Logs: failures return before reserve; no additional diagnostics.

Tests: `tests/test_append_prepared.py` `tests/test_append_stage_order.py` `tests/test_append_extent.py`
