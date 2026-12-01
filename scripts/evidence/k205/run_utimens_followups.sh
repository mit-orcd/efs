#!/bin/bash
# K205 utimens() review follow-ups (docs/status/2026-11/k205-utimens-once-20261130.md): units, live tests, a healthy
# cluster, mutants, sanitizers. The tree under test is unpacked at $HOME/efs-k205/after (`git archive <commit>`); logs
# go to $HOME/efs-k205/out; ports 18700 to 18799. Linux, FUSE, Python 3.9 or newer. Remove $HOME/efs-k205 afterwards.
A=$HOME/efs-k205/after; O=$HOME/efs-k205/out; mkdir -p $O/tmp; cd $A || exit 1
export TMPDIR=$O/tmp EFS_K205_PORTS=18700-18799 EFS_EVIDENCE_PORTS=18700-18799
make -j8 all tests/faults/efsd > $O/build.log 2>&1; echo "build rc=$?"
sha256sum tests/faults/efsd efs-fuse
C="test_txn test_txn_retire test_meta_apply test_pub_stage test_k211_pin_claim test_sim test_append_cleanup test_lane_bootstrap_recovery test_mtime_barrier
 test_append_receipt test_expiry test_kv_reader_gate test_lock test_namespace_session test_retained_namespace_audit
 test_session_fence_guard test_session test_txn_resolve_faults"
for t in $C; do { make -s tests/$t && timeout 600 ./tests/$t; } > $O/$t.log 2>&1; echo "$t rc=$?"; done
{ make -s tests/faults/test_reduce_scan_unlocked && timeout 600 ./tests/faults/test_reduce_scan_unlocked; } > $O/test_reduce_scan_unlocked.log 2>&1
echo "test_reduce_scan_unlocked rc=$?"
P="submit_unknown_tag txn_decision_sweep close_effects k136_stage_hint_fill k165_drop_faults propose_hold_ownership
 alloc_value_guard txn_batch_apply txn_batch_mixed put_drain mtime_prepare_batch
 append_owner_guard u4_utimens_receipt k134_mtime_rerun txn_stack_frames k136_parent_lifetime pending_create_command
 txn_parts_bounds append_prepare_batch k165_report_wait k194_report_resolve atomic_append_host report_log_coverage
 report_partial_verdict txn_recovery_priority recovery_pin_owner apply_unsupported txn_apply_exact dir_migrate_visibility
 host_read_deadline k161_retained_create_parent k189_still_local k32_entry_count mkdir_admission_apply namespace_bounds
 namespace_envelope_fixture prepare_bounds prepare_cohort query_retained_orphan read_retry_budget sim_be64_d5
 txn_coord_read_index txn_read_authority txn_read_reuse"
for t in $P; do timeout 300 python3 tests/test_$t.py > $O/$t.log 2>&1; echo "$t rc=$?"; done
timeout 300 python3 tests/mkdir_alloc_claim_gate.py > $O/mkdir_alloc_claim_gate.log 2>&1; echo "mkdir_alloc_claim_gate rc=$?"
for t in test_k205_utimens_stopped test_k205_prepare_stopped test_k205_forward_cut; do
  timeout 120 python3 tests/$t.py > $O/$t.log 2>&1; echo "$t rc=$?"; done
# a healthy cluster: no legitimate proposal is refused by the new check
EFS_K205_KEEP=1 timeout 600 python3 scripts/evidence/k205/rates.py . 10 > $O/rates-keep.log 2>&1; echo "rates rc=$?"
grep '^K205 rates' $O/rates-keep.log; grep -i keep $O/rates-keep.log | head -3
K=$O/tmp/efs-k205r-*/c
echo "refused-proposal lines: $(cat $K/n?.log | grep -c 'refused proposal tag') in $(ls $K/n?.log | wc -l) daemon logs of that cluster"
timeout 1800 python3 scripts/evidence/k205/mutants_utimens.py . > $O/mutants.log 2>&1; echo "mutants rc=$?"; cat $O/mutants.log
{ printf '%s|tests/%s\n' txn test_txn txn_retire test_txn_retire pub_stage test_pub_stage k211_pin_claim test_k211_pin_claim sim test_sim
  for t in submit_unknown_tag txn_decision_sweep close_effects k136_stage_hint_fill k165_drop_faults propose_hold_ownership \
    txn_batch_apply txn_batch_mixed mtime_prepare_batch append_owner_guard u4_utimens_receipt apply_unsupported txn_apply_exact; do echo "$t|tests/test_$t.py"; done
  echo "k205_utimens_stopped_live|tests/test_k205_utimens_stopped.py"; echo "k205_prepare_stopped_live|tests/test_k205_prepare_stopped.py"
} > $O/san.list
for mode in tsan asan; do
  L=$O/san-$mode; mkdir -p $L $O/shim-$mode
  # -Wno-tsan: two harnesses include apply_ring.h, whose fence gcc refuses to instrument under their -Werror
  case $mode in tsan) f="-fsanitize=thread -Wno-tsan" ;; *) f="-fsanitize=address,undefined -fno-omit-frame-pointer" ;; esac
  printf '#!/bin/sh\nexec /usr/bin/gcc %s "$@"\n' "$f" > $O/shim-$mode/cc; chmod 755 $O/shim-$mode/cc
  EFS_SAN_LOGDIR=$L EFS_SAN_ONLY="meta_apply txn k205_forward_cut_live" timeout 1500 bash tests/sanitizer_check.sh $mode > $O/san-$mode.log 2>&1
  echo "san $mode default rc=$? $(grep '^VERDICT' $O/san-$mode.log)"
  cp $O/san.list $O/san-$mode.list; [ $mode = asan ] && sed -i '/^txn_apply_exact|/d' $O/san-$mode.list
  (cd $L/build && PATH=$O/shim-$mode:$PATH EFS_SAN_LIST=$O/san-$mode.list EFS_SAN_LOGDIR=$L-own \
     timeout 1500 bash tests/sanitizer_check.sh $mode) > $O/san-$mode-own.log 2>&1
  echo "san $mode own rc=$? $(grep '^VERDICT' $O/san-$mode-own.log)"
done
# this harness never frees its own scan copies (dump_cb): its AddressSanitizer run has no leak check
(cd $O/san-asan/build && PATH=$O/shim-asan:$PATH ASAN_OPTIONS=detect_leaks=0 timeout 600 python3 tests/test_txn_apply_exact.py) \
  > $O/asan-txn_apply_exact.log 2>&1; echo "san asan txn_apply_exact, no leak check, rc=$?"
echo "listeners=$(ss -ltnH | awk '{print $4}' | grep -cE ':187[0-9][0-9]$') mounts=$(grep -c efs-k205 /proc/mounts)"
echo ALL-DONE
