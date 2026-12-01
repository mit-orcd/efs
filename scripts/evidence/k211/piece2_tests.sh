#!/bin/bash
# piece2_tests.sh TREE units|mounted [tests|control]  (K211 piece 2). "units" builds TREE and runs the unit list with no
# IP socket allowed. "mounted" runs the mounted tests, then the append_beside shapes: below, past, beside five times
# each; "control" runs beside five times and the other shapes once; "tests" stops after the mounted tests.
# Copy this script into a run directory that holds the built (or to be built) trees by name, without graphify-out/,
# and run it from there. Linux, ports 19500-19599, every step at most 290 s; leftover processes and mounts of this
# directory are stopped; exit 99 on a kernel error in the journal.
R=$(cd "$(dirname "$0")" && pwd); T=$1; P=$2; cd "$R/$T" || exit 2
export PYTHONDONTWRITEBYTECODE=1 EFS_EVIDENCE_PORTS=19500-19599 EFS_EVIDENCE_REUSE=1
mkdir -p "$R/logs/$T" "$R/tmp"
run() { # NAME COMMAND...
  local name=$1 start log rc; shift; start=$(date +%s); log=$R/logs/$T/$name.log; rm -rf "$R/tmp/$name"; mkdir -p "$R/tmp/$name"
  TMPDIR=$R/tmp/$name timeout -k 5 290 "$@" > "$log" 2>&1; rc=$?
  for p in /proc/[0-9]*; do x=$(readlink "$p/exe" 2>/dev/null) || continue
    case $x in "$R"/*) echo "SWEEP kill ${p#/proc/} $x"; kill -9 "${p#/proc/}" ;; esac; done
  awk -v b="$R" 'index($2,b)==1{print $2}' /proc/mounts | while read -r m; do echo "SWEEP umount $m"; fusermount3 -u -z "$m"; done
  echo "$name rc=$rc wall=$(( $(date +%s)-start ))s"
  [ $rc = 0 ] || tail -6 "$log" | cut -c1-300
  err=$(journalctl -k -p err --since "@$start" --no-pager 2>/dev/null | grep -v '^-- ')
  [ -z "$err" ] || { echo "KERNEL ERRORS, stopping:"; echo "$err" | tail -5; exit 99; }
  return $rc
}
U="test_meta_apply test_pub_stage test_k211_pin_claim test_append_transaction test_append_cleanup test_append_interleave test_txn test_txn_retire test_sim"
if [ "$P" = units ]; then
run build make -j8 efsd efs-fuse efs-mgmt libefs.a tests/faults/efsd tests/faults/symlink-replay-client \
    tests/faults/fullwait-client tests/faults/flock-client tests/faults/mapttl-client $(for b in $U; do echo tests/$b; done) || exit 3
grep 'warning:' "$R/logs/$T/build.log" | sed 's/\[.*//' | sort | uniq -c | cut -c1-200
cc -O2 -o "$R/nonet" scripts/evidence/k171/nonet.c || exit 3
sha256sum efsd efs-fuse efs-mgmt tests/faults/efsd | cut -c1-16,65-
for b in $U; do run $b "$R/nonet" ./tests/$b; done
for t in append_images_one_shard append_cohort append_reserve_budget k191_one_file k191_close_step k191_owed_abandon k171_append_identity k171_append_handoff u4_utimens_receipt k170_open_flush k32_entry_count pub_unit_setup pub_units txn_batch_apply txn_stack_frames k161_retained_create_parent k165_report_wait k189_still_local k194_report_resolve fin_abort_handoff txn_recovery_priority recovery_pin_owner txn_decision_sweep client_memory k122_report_loop k170_drain_scratch k171_reclaim_count k171_report_wait k176_flush_park k38_stale_span_replay pressure_admission pressure_contention pressure_wait_budget put_pool_budget report_pressure report_snapshot_locks stale_recovery create_retry_identity create_request getchunks_budget host_cover_route hintless_ladders inode_writer_view_budget k137_status_map k165_pin_source k171_held_unit_deadline k171_unit_gate k38_report_bound lane_bootstrap_rpc lane_bootstrap_host lane_bootstrap_export lookup_parent_wire lane_writer_view_rpc lane_writer_host lock_apply_verdict namespace_bounds mount_identity_rpc opid_admission permission_metadata_question pressure_cohort propose_hold_ownership publication_rpc readdir_source_cursor report_log_coverage readdir_reply_boundary report_inode_only report_frame_boundary report_retry_eof report_resolved_retry report_zero_eof stage3_getchunks_proofs symlink_read_rpc u4_xattr_receipt u4_readdir_retry u4_wait_wire writer_view_rpc w155_report_resolve xattr_rpc_identity receipt_pending_pressure w155_receipt_table append_owner_guard mtime_prepare_batch k211_append_beside k205_prepare_stopped k205_forward_cut k191_failed_append k191_late_reserve k129_idle_appender k129_dead_appender k137_shared_append k137_foreign_hold k142_ordered_wait k187_held_read_grow k42_peer_stop_open report_stepdown append_sequence k171_halted_leader_abandon k209_late_prepare k207_otrunc_writer pub_unit_forward_abort k43_coordinator_kill k190_swept_base_live k205_utimens_stopped alloc_value_guard append_catchup_host append_extent append_host_authority append_reservation_reply applied_interval append_prepare_batch append_single_host append_session_host applied_cursor atomic_append_host apply_unsupported apply_ring close_retire_batch cohort_oversize close_effects close_retire_fastpath cursor_checkpoint feature_discovery_status dir_migrate_visibility dir_migrate_route gc_fragment_backlog forward_once gc_reap_shutdown gc_backlog_idle gc_verdict gc_inode_fanout host_durable_dispatch heartbeat_shutdown host_checkpoint getchunks_collect_retry host_outbox host_pending_entries host_batch_handoff host_retire k121_recapture k126_rename_split_absent k134_mtime_rerun k136_stage_hint_fill k136_digest_kinds k138_replay k149_rename_victim_order k150_lock_proof k150_collect_gate k159_lease_intent_wait k160_hosted_slot k165_drop_faults k159_lookup_replaced k167_victim_lease_recheck k196_txid_unique kv_prefix_worker lookup_parent_boundary lease_submission_proof lookup_replacement lookup_path_authority lookup_group_plan namespace_admission_rounds namespace_session_apply namespace_owner_once lookup_read_group namespace_authority namespace_leader_route pack_base_reads namespace_receipt_pending prepare_wait_progress p3j_private not_running_answer pack_object_remote publication_session_reuse pending_create_command publication_host prepare_cohort put_submission_proof prepare_bounds put_drain publication_persistence put_orphan_spin put_ticket_settle_apply query_stats_snapshot queued_read_control raft_pending_reads read_control_host query_policy_forward read_retry_budget raft_ack_window query_target_route raft_read_admission readindex_admission readindex_pair raft_read_probe readindex_tickets receive_persist report_forward readindex_publish reap_fairness readindex_operation rebuild_local_authority report_session_apply readindex_result remote_cmd_halted_peer retained_create_authority remote_cmd_stopping_leader report_activation session_register_verdict report_owner_prepare report_partial_verdict report_session_admission session_admission session_cleanup_cli session_finish_retry session_combined_group stage3_gh_capture trunc_gc_fairness truncate_read_reuse txn_batch_mixed txn_read_authority u4_flock_receipt symlink_create_gate submit_unknown_tag txn_apply_retry storage_fence_members txn_read_reuse txn_recover_thread u4_hold_receipt tests_for unlink_verdict write_prof u4_setattr_receipt xattr_wire k170_replay_refusal k171_buffer_admission k171_commit_wait put_phase put_retry_budget put_window_callers replay_fan_budget write_budget host_read_deadline fold_observation writer_fence_merge write_queue; do
  run test_$t "$R/nonet" python3 tests/test_$t.py; done
run test_append_cleanup_retry "$R/nonet" python3 tests/faults/test_append_cleanup_retry.py
for c in getchunks query pinned report mkdir bounded view lane_view publication; do
  run k114_read_sites-$c "$R/nonet" python3 tests/test_k114_read_sites.py $c; done
run test_create_retry_integrated "$R/nonet" python3 tests/faults/test_create_retry_integrated.py
echo UNITS DONE; exit 0
fi
for t in k211_append_beside k205_prepare_stopped k205_forward_cut k191_failed_append k191_late_reserve k129_idle_appender \
         k129_dead_appender k137_shared_append k137_foreign_hold k142_ordered_wait k187_held_read_grow k42_peer_stop_open \
         report_stepdown append_sequence k171_halted_leader_abandon k209_late_prepare k207_otrunc_writer \
         pub_unit_forward_abort k43_coordinator_kill k190_swept_base_live k205_utimens_stopped k204_pin_finish k204_own_marks; do
  run test_$t python3 tests/test_$t.py; done
run test_k114_append python3 tests/test_k114_false_cut.py append
run test_k188_rewrite python3 tests/test_k188_held_append.py rewrite
run test_k188_cut python3 tests/test_k188_held_append.py cut
run test_k188_rest python3 tests/test_k188_held_append.py open closed stale-cut lost relen held
echo TESTS DONE
[ "$3" = tests ] && exit 0
shape() { # NAME-SUFFIX SHAPE
  run shape-$2-$1 python3 scripts/evidence/k190/append_beside.py 60 $2
  grep -aE '^append_beside: (shape|aborted)' "$R/logs/$T/shape-$2-$1.log" | cut -c1-900; }
if [ "$3" = control ]; then
for i in 1 2 3 4 5; do K190_TRACE=$R/logs/$T/trace-beside-$i shape $i beside; done
for s in below past one idle closed below-idle; do K190_TRACE=$R/logs/$T/trace-$s-1 shape 1 $s; done
else
for i in 1 2 3 4 5; do for s in below past beside; do K190_TRACE=$R/logs/$T/trace-$s-$i shape $i $s; done; done
fi
echo SHAPES DONE
