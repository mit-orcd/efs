# Which transport the mounted tests use when RDMA is asked for, December 28, 2026

**Verdict: 112 test scripts set TCP in their own source, so an outside `EFS_TRANSPORT=rdma` does not reach them.** Read on
`devel` `9f147251d8d7`; nothing was run. Regenerate: `python3 scripts/evidence/tests_transport/table.py`
(its text comes from `scripts/evidence/tests_transport/page.md`).

| With `EFS_TRANSPORT=rdma` set outside | in `budgets.tsv` | run by hand |
|---|---|---|
| follows | 116 | 8 |
| forces TCP | 90 | 22 |
| own switch | 3 | 2 |
| drops it (auto) | 3 | 1 |
| forces RDMA | 0 | 4 |
| not determined | 12 | 4 |
| starts no cluster | 18 | 23 |

Covered: every script in `tests/budgets.tsv`, `tests/live` and `tests/posix` that mounts or starts daemons.
`*` not in `budgets.tsv`. `†` starts daemons, mounts nothing.

- **follows:** nothing in the source overrides the outside setting. **own switch:** takes its own option or variable
  (TCP unless given) and ignores `EFS_TRANSPORT`, so it runs TCP here. **drops it:** filters `EFS_*` out, so the product's `auto` picks.
  **starts no cluster:** runs on a mount it is given, or on stubs.
  **not determined:** the reading found no start of a daemon with the outside environment; count none of them as RDMA.
- `test_fixture_interrupt.py` (stubs) already refuses a hard-coded transport in `test_ao_readdir_live`,
  `test_dir_ops_busy`, `test_k22_leader_admission`, `test_k22_snapshot_import` and `test_w130_dir_fault`.
- **How far to trust it:** a text reading, not a run. It agrees with the `MEMBER-TRANSPORT` lines of the 12 files of
  this table that ran in the lock rounds on fcstor003 (`d184-held-answer-design.md` on branch `claude/d184-held-answer`).
  A test that imports another one's helper is classed by the helper's line (`via`), which can be wrong.
- **One disagreement:** `live/fragment_integrity.py` sets TCP (via `live/ticket_put.py:116`, unchanged since the 1.0.1
  gate commit), yet the [1.0.1 gate page](gate101-final-run-20261225.md) says its daemons logged `mlx5_0`. The test removes its logs when it passes, so that reading may come from another
  cluster's logs; not resolved.

## Pages that say "over RDMA"

- [1.0.1 results](gate101-final-run-20261225.md), "a whole `make -i test-long` ... on node9900 over RDMA": the list holds
  the TCP-forcing tests below, so at most the "follows" ones ran on RDMA; no transport proof is cited. The three
  reds named there (K133, K211, K432 tests) are all "follows".
- Batch groups OR, SIR and the other own runs: each repetition needs every `MEMBER-TRANSPORT` line on RDMA
  (`candidate_run.rep_unshown()`, since November 26), so a TCP-forcing test cannot pass as RDMA there.
- [1.0.1 notes](../../release-notes/alpha-1.0.1.md), "the POSIX suites over TCP and over RDMA": holds; part 5 checked the
  transport and the POSIX suites set none themselves.
- [1.0 notes](../../release-notes/alpha-1.0.md), L25, "POSIX suites over RDMA with three members on three hosts": no
  TCP-forcing test in it, but [its gate report](release-gate-d6c2a095ec2a-20261221.md) cites no transport line.
- 1.0.1 part 5 per step ("RDMA shown on 27 steps"): the three TCP steps are declared. For the other 27,
  `candidate_run.cell_unshown()` reads the shared cluster's logs and a step's own logs **only where it kept some**; a
  step with a private cluster and no kept log passes on the shared ones. Which steps kept logs was not checked.

Not covered: claims about single tests (K rows, defect pages) and pages before December other than the above.

## follows

`live/a11_revoke_timing.py` \*, `live/bb_overlay_authority.py` \*, `live/e2_peer_stop_loop.py` \*, `live/gate_k9_append_load.sh` \* †, `live/k54_member_down_unmount.py` \*, `live/member_stop_loop.py` \*, `live/rdma_posix_gates.sh` \*, `live/server_wrapper_start.py` \*, `test_ao_readdir_live.py`, `test_b6_room_claimant.py`, `test_b6_unavailable.py`, `test_b_geometry.py`, `test_bench_cli.py` †, `test_cluster_stop.py`, `test_conn_idle_reap.py`, `test_d39_model.py` †, `test_d39_parallel.py` †, `test_d39_shard_coverage.py` †, `test_d4_plateau.py`, `test_d4_progress.py`, `test_decoder_refusal.py` †, `test_dir_ops_busy.py`, `test_efsd_cap_refusals.py` †, `test_expiry_policy_live.py`, `test_gate_rounds_cancel.py` †, `test_k005_fenced_mutations.py`, `test_k05_mount_gate.py`, `test_k075_k048_migrate_set.py`, `test_k102_removed_inode_flush.py`, `test_k106_accept_starved.py`, `test_k110_barrier_history.py`, `test_k130_leader_change.py`, `test_k130_rewrite_after_span.py`, `test_k133_orphan_bodies.py`, `test_k135_refused_full_put.py`, `test_k150_live_collect.py`, `test_k152_double_stale.py`, `test_k176_full_store.py`, `test_k190_dead_set.py`, `test_k190_split.py`, `test_k190_swept_base_live.py`, `test_k190_wave.py`, `test_k201_forced_unmount.py`, `test_k201_mounted.py`, `test_k201_twoends.py`, `test_k204_own_marks.py`, `test_k204_pin_finish.py`, `test_k205_forward_cut.py`, `test_k205_write_stopped.py`, `test_k207_otrunc_writer.py`, `test_k209_late_prepare.py`, `test_k211_turn_content.py`, `test_k217_dropped_read.py`, `test_k217_shapes.py`, `test_k218_utimens_concurrent.py`, `test_k225_patched_image.py`, `test_k22_leader_admission.py`, `test_k22_snapshot_import.py`, `test_k237_again_wait.py`, `test_k252_mounted.py`, `test_k293_rename_cells.py`, `test_k299_recovery_void.py`, `test_k33_autoid.py` †, `test_k33_bookkeeping.py`, `test_k33_client_view.py`, `test_k33_growth.py`, `test_k33_interrupt.py`, `test_k33_join_retry.py` †, `test_k33_log_generations.py` †, `test_k33_payload.py`, `test_k33_seed_loss.py`, `test_k34_stop_put.py`, `test_k35_fsync_degraded.py`, `test_k363_rebuild_bad_source.py`, `test_k36_recovery.py`, `test_k36_segment_recovery.py`, `test_k37_segment_rebuild.py`, `test_k383c_recovery_hold.py`, `test_k384_fenced_overwrite.py`, `test_k388_order.py`, `test_k38_protection_now.py`, `test_k38_shared_chunk_pressure.py`, `test_k38_swept_hint_live.py`, `test_k392_mounted.py`, `test_k392_verdict.py`, `test_k398_fsync_mounted.py`, `test_k398_mount_beside.py`, `test_k398_reformat.py`, `test_k398_six_member.py`, `test_k398_ten_store.py` †, `test_k403_cells.py`, `test_k403_write_latch.py`, `test_k41_packer_placement.py`, `test_k423_burst_space.py`, `test_k42_peer_stop_open.py`, `test_k42_reap_owed.py`, `test_k431_fenced_stop.py`, `test_k432_k425_mounted.py`, `test_k441_lock_release.py`, `test_k441_stop_close.py`, `test_k452_stop_leaderless.py`, `test_k457_eio_mounted.py`, `test_k474_base_lost.py`, `test_k494_empty_roots.py` †, `test_k498_unformed_inbox.py` †, `test_k566_exit_log_mounted.py`, `test_k90_unmount_enospc.py`, `test_member_limit.py`, `test_mkfs_salt_race.py` †, `test_operator_workflows.py`, `test_pack_dup_candidate.py`, `test_pub_unit_forward_abort.py`, `test_put_quota_reclaim.py`, `test_qualify_driver.py`, `test_query_first_catalog.py`, `test_resync_admission.py` †, `test_sanitizer_run.py`, `test_soak_deep_phase_only.py` †, `test_soak_names_launch.py` †, `test_stop_progress.py`, `test_w125_harness.py`, `test_w130_dir_fault.py`, `test_w153_formation.py` †, `test_w159_apply_wait.py`.

## forces TCP: with a reason in the source

| Test | Reason |
|---|---|
| `live/raft_read_freshness.py:183` \* † | cuts the leader off with TCP relays |
| `live/server_shutdown.py:20` \* † | sends partial TCP frames |
| `test_mount_silent_member.py:255` | the silent member accepts TCP connections and never answers |
| `test_soak_transport.py:80` † | tests soak.py's --transport switch (no real cluster) |
| `test_transport_select.py:19` | tests the transport selection itself |

## forces TCP: no reason in the source

`live/append_oracle_cluster.sh:20` \*, `live/checkpoint_sync_fault.py:75` \* †, `live/fragment_integrity.py (via live/ticket_put.py:116)` \*, `live/gate_k28_five_node.sh:22` \*, `live/gc_retained_table.py:32` \*, `live/get_pair_deadline.py:44` \* †, `live/io_stats_smoke.py (via live/ticket_put.py:116)` \*, `live/k109_stalled_member_unmount.py:162` \*, `live/k13_ticket_cluster.py:38` \*, `live/k475_silent_live.py:218` \*, `live/metrics_e2e.py:72` \*, `live/metrics_smoke.py:16` \*, `live/posix_low_cache.py:169` \*, `live/publication_pending.py:18` \* †, `live/query_publication.py:32` \*, `live/reclaim_crash.py:48` \*, `live/replay_close_cleanup.py:21` \* †, `live/ticket_put.py:116` \*, `live/ticket_put_cluster.py (via live/ticket_put.py:116)` \*, `live/w154_rebuild_on_return.py:48` \*, `posix/posix_expiry.py:127`, `test_bench_published.py:24`, `test_e3_catchup.py:41`, `test_k062_shrink_regrow.py:25`, `test_k106_inflight_live.py:216`, `test_k114_false_cut.py:82`, `test_k114_read_sites_live.py:54`, `test_k120_flock_resend.py:109` †, `test_k121_client_refresh.py:30`, `test_k121_decision_rows.py:35`, `test_k121_dup_entry.py:39`, `test_k121_fwd.py:33`, `test_k121_late_entry.py:201`, `test_k121_late_truncate.py:72`, `test_k121_log_counts.py (via test_k121_late_entry.py:201)`, `test_k121_pin_recovery.py:33`, `test_k121_unlink_link.py:32`, `test_k122_late_report.py:60`, `test_k126_client_refresh.py:42`, `test_k126_rename_guard.py:33`, `test_k126_victim.py:52`, `test_k128_utimens_writer.py:67`, `test_k128_writer_stall.py (via test_k128_utimens_writer.py:67)`, `test_k129_dead_appender.py:47`, `test_k129_idle_appender.py:47`, `test_k136_removed_parent.py:15`, `test_k136_replica_digest.py:24`, `test_k136_utimens_lanes.py:23`, `test_k137_foreign_hold.py:59`, `test_k138_split_admission.py:52`, `test_k142_ordered_wait.py:33`, `test_k146_flock_release_retry.py:30`, `test_k146_unlock_refused_window.py:33`, `test_k148_dead_coordinator.py:44`, `test_k149_rename_stale_victim.py:46`, `test_k154_foreign_retry.py:62`, `test_k154_prepared_retry.py:40`, `test_k157_stop_lock.py:61`, `test_k166_after_rmdir.py:24`, `test_k168_hint_down.py (via live/ticket_put.py:116)`, `test_k171_cap_removed.py:319`, `test_k171_close_slow_put.py:125`, `test_k171_exit_overwrite.py:39`, `test_k171_idle_kick.py:44`, `test_k184_create_stale.py:147`, `test_k185_read_truncate.py:45`, `test_k187_held_read_grow.py:29`, `test_k188_flush_after_truncate.py:29`, `test_k188_held_append.py:60`, `test_k189_commit_aborted.py (via test_k189_name_matrix.py:100)`, `test_k189_mkdir_exclusive.py:228`, `test_k189_name_matrix.py:100`, `test_k189_split_existing.py (via test_k189_name_matrix.py:100)`, `test_k190_size_past_refused.py:369`, `test_k191_failed_append.py:29`, `test_k191_late_reserve.py:36`, `test_k192_mknod_burst.py:91`, `test_k193_kind_errnos.py (via test_k189_name_matrix.py:100)`, `test_k195_read_unflushed_truncate.py:32`, `test_k206_namespace_live.py:123`, `test_k211_append_beside.py:38`, `test_k212_append_read.py:40`, `test_k21_flock_admission.py:31`, `test_k221_rename_unlinked_dest.py:95`, `test_k226_lock_release_mounted.py:85`, `test_k226_waiter_owed_mounted.py:89`, `test_k227_partial_unlock_mounted.py:82`, `test_k228_setlkw_open.py:82`, `test_k231_open_unlinked.py:216`, `test_k235_ofd_release_mounted.py:139`, `test_k236_cross_mount.py:200`, `test_k240_report_no_id.py:57`, `test_k338_hidden_write.py:30`, `test_k43_coordinator_kill.py:55`, `test_k48_readdir.py:20`, `test_k498_init_once.py:210` †, `test_k54_member_down_fence.py (via live/ticket_put.py:116)`, `test_k88_chunk_hints_live.py:27` †, `test_k96_status_slots_live.py:30` †, `test_posix_low_cache_driver.py (via live/posix_low_cache.py:169)`, `test_read_own_bytes.py:28`, `test_read_proof_shutdown.py:36` †, `test_renamed_truncate_live.py:22`, `test_report_stepdown.py:158`, `test_smoke_symlink.py:23`, `test_startup_signal.py:107`, `test_w166_authority.py:35`.

## own switch

`faults/harness.py`, `live/append_failover.py` \*, `live/gc_reclamation.py` \*, `test_append_failover_accounting.py`, `test_k171_halted_leader_abandon.py`.

## drops it (auto)

`live/fragment_tail_smoke.py` \*, `test_direct_io_required.py`, `test_env_removed.py`, `test_settings_listing.py`.

## forces RDMA

`live/rdma_async_commit.py` \*, `live/rdma_degraded_read.py` \*, `live/rdma_four_node_qualification.sh` \*, `live/rdma_installed_load.py` \*.

## not determined

`live/efs_process_resources.py` \* †, `live/expiry_backlog.py` \* †, `live/expiry_soak.py` \* †, `live/gate_rounds.py` \* †, `test_applied_checkpoint_oracle.py` †, `test_cli_docs.py` †, `test_gate101_scripts.py` †, `test_k33_setup.py`, `test_memory_rule.py` †, `test_pump_logging.py`, `test_qualify_rdma_live.py` †, `test_retired_root_markers.py`, `test_server_processes.py` †, `test_soak_prepare_continuous.py` †, `test_soak_start_continuous.py` †, `test_task_i_host_guard.py` †.

## starts no cluster

`live/chmod_truncate.py` \*, `live/concurrent_extend_eof.py` \*, `live/efs_commands_nfs.py` \*, `live/efs_query_policy.py` \*, `live/efs_query_policy_fault.py` \*, `live/efs_query_target_compare.py` \*, `live/exclusive_create_visibility.py` \*, `live/fsync_admission.py` \*, `live/k52_four_host.py` \*, `live/k52_readback.py` \*, `live/posix_cache_fixture.py` \*, `live/query_large_delta.py` \*, `live/query_page_close.py` \*, `live/report_eof_contract.py` \*, `live/tiny_md5_publication.py` \*, `posix/compare.py` \*, `posix/memo_two_users.py` \*, `posix/posix_2client.py` \*, `posix/posix_extras.py` \*, `posix/posix_identity.py` \*, `posix/posix_persist.py` \*, `posix/posix_root.py` \*, `posix/posix_suite.py` \*, `test_build_libfuse.py`, `test_candidate_run.py`, `test_client_processes.py`, `test_client_ready.py`, `test_client_stop.py`, `test_destructive_guards.py`, `test_fixture_interrupt.py`, `test_k137_shared_append.py`, `test_k177_stop_window.py`, `test_k190_unmount_hold.py`, `test_k205_prepare_stopped.py`, `test_k205_utimens_stopped.py`, `test_make_test_recipe.py`, `test_metrics_e2e_report.py`, `test_shutdown_blocked_io.py`, `test_shutdown_stuck_worker.py`, `test_soak_close_continuous.py`, `test_stop_blocked_stderr.py`.
