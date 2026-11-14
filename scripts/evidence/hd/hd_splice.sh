#!/bin/bash
# usage: hd_splice.sh TREE LABEL -- every python test that splices or mentions the raft_host proposal/apply code, plus the four dir-op tests
T=$1; L=$2; A=$HOME/efs-artifacts/taskHD-20261114
export TMPDIR=$HOME/efs-taskHD/tmp/$L; mkdir -p $TMPDIR
cd $HOME/efs-taskHD/$T
for t in test_append_cohort test_append_host_authority test_append_prepare_batch test_append_single_host test_apply_unsupported \
  test_atomic_append_host test_dir_migrate_route test_gc_verdict test_host_durable_dispatch test_host_view_spin test_k136_stage_hint_fill \
  test_kv_leader_pressure test_lock_apply_verdict test_meta_cmd_namespace test_mtime_prepare_batch test_prepare_cohort \
  test_propose_hold_ownership test_raft_read_admission test_readindex_admission test_readindex_publish test_readindex_tickets \
  test_receive_persist test_session_combined_group test_session_finish_retry test_session_register_verdict test_shutdown_bounded \
  test_submit_unknown_tag test_txn_apply_exact test_txn_apply_retry test_dir_ops_busy test_w130_dir_fault test_ao_readdir_live test_unlink_verdict; do
  python3 tests/$t.py > $A/$L-$t.log 2>&1; echo "$t rc=$?" >> $A/$L.rcs
done
echo done > $A/$L.done
