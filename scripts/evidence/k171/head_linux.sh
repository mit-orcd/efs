#!/bin/bash
# K171 commit 3: every Linux part on one head, in a tree ~/efs-k171/<tree> made with git archive. Each step has
# its own limit under 300 s.   usage (in screen): head_linux.sh <tree> <commit> unit|mounted
# Results: ~/efs-k171/logs/<tree>-<part>/summary.txt (one rc= line per step), then done. mounted needs the
# build of unit. Mounted steps keep their own logs under ~/efs-k171/logs/mount (mount_run.sh).
tree=$1 C=$2 part=$3
root=$HOME/efs-k171; L=$root/logs/$tree-$part; export TMPDIR=$root/tmp; mkdir -p "$L" "$TMPDIR"
cd "$root/$tree" || exit 2
S=$L/summary.txt; K=scripts/evidence/k171
step() { local n=$1; shift; local s=$(date +%s); timeout 290 "$@" >"$L/$n.log" 2>&1; local rc=$?
    echo "$n rc=$rc seconds=$(($(date +%s) - s))" >>"$S"; }
mounted() { local n=$1; shift; local s=$(date +%s)
    timeout 295 bash $K/mount_run.sh "$tree-$n" "$tree" "$@" >"$L/$n.log" 2>&1
    local rc=$(sed -n "s/^$tree-$n rc=\([0-9]*\) .*/\1/p" "$L/$n.log")
    echo "$n rc=${rc:-notrun} seconds=$(($(date +%s) - s)) | $(grep -E 'PASS|FAIL|VERDICT' "$root/logs/mount/$tree-$n.out" 2>/dev/null | tail -1 | cut -c1-160)" >>"$S"; }
case $part in
unit)
    step build make -j16 EFS_GIT_ID="$C" efs-fuse efs-mgmt efsd tests/faults/efsd tests/faults/symlink-replay-client tests/faults/fullwait-client tests/faults/mapttl-client libefs.a
    sha256sum efs-fuse efs-mgmt efsd tests/faults/efsd >"$L/binaries.sha256"
    for p in core tree rows k153; do step $p bash $K/progress_linux.sh "$L/$p" "$C" $p; done
    step progress_mutants python3 $K/progress_mutants.py
    step pool_mutants_1 python3 $K/pool_mutants.py writeback: PUT: stamp: "a refused step" ledger: stream: RPC: admission: batch: scope-loop: errno:
    step pool_mutants_2 python3 $K/pool_mutants.py append: identity:
    step pool_mutants_4 python3 $K/pool_mutants.py K191: K172:
    step pool_mutants_3 python3 $K/pool_mutants.py handoff: commit: stage: kick: lock: slots: budget: REPORT: window: entry: conn: lookup:
    # Every harness commit 4 changed, the ones that do not build on macOS included. The two that take a case
    # argument (k114_read_sites, node_waiter_cut) run in the tree part, one command per case.
    for t in append_sequence create_request create_retry_ack create_retry_identity dual_ladder_not_primary \
        getchunks_budget k150_collector k32_entry_count lease_admission_lock lease_edge_rpc \
        lease_request metadata_retry_budget opid_admission publication_session_rpc put_ticket_rpc \
        put_ticket_owner w155_identified_resolve put_drain append_reserve_budget append_stage_order namespace_bounds \
        u4_wait_owner k122_report_loop k171_progress k191_owed_abandon fuse_lease_retention open_lease \
        k21_retry_fairness u4_wait_close stop_dirty_drain open_retry_fairness k171_append_identity k170_open_flush conn_checkout_budget node_probe_exchange node_reprobe resolver_deadline \
        client_memory k191_one_file k191_close_step report_resolved_retry k171_held_unit_deadline dual_ladder_not_primary \
        k170_drain_scratch k176_full_ask pressure_admission pressure_contention pressure_notifications \
        pressure_signals pressure_wait_budget write_budget; do
        step edited-$t python3 tests/test_$t.py
    done
    # K170 (wave 152) sits on the reserve loop and the unit gate: its two sets the rows part does not run
    for m in open_flush replay_delta; do step k170_${m}_mutants python3 scripts/evidence/k170/${m}_mutants.py; done
    # devel 9265e5116 (wave 156) and a1898c463: the read path, the start-up waits and the efficiency changes beside this branch's changes
    for t in k185_read get_integrity read_failure_admission read_refs_window client_metadata_authority \
        opid_refresh_ack report_units_fast store_mkdir k188_written_end report_retry_eof mount_identity_rpc u4_xattr_receipt xattr_rpc_identity; do
        step merged-$t python3 tests/test_$t.py
    done
    # devel 510e9a496 (wave 157, protocol 9): the status map, the errno of a changed name, the version pins
    for t in k137_status_map unlink_authority_errno report_session_admission declaration_gate_handler live_protocol_version k163_stale_hint; do
        step merged-$t python3 tests/test_$t.py
    done
    step merged-gc_status_expiry python3 tests/test_gc_status_expiry.py ./efs-mgmt
    # the member-view waits (monotonic clock) have no sliced harness: the unit binary builds the whole file
    step member_view bash -c 'make EFS_GIT_ID="$0" tests/test_member_view && ./tests/test_member_view' "$C"
    step append bash $K/append_linux.sh "$L/append"
    for t in append_prepared meta_flush_batch put_drain report_pressure report_stepdown w155_report_resolve \
        w166_authority write_acceptance_gate write_gate_refusal k33_payload; do
        step unit-$t python3 tests/test_$t.py
    done
    common="wb_interface open_interface put_window_interface u1_owned_write k170_drain_scratch write_gate_refusal \
k171_progress k171_ticket_wait k171_report_wait k171_unit_gate k171_append_handoff k171_append_identity k191_owed_abandon k191_one_file \
k171_commit_wait k171_buffer_admission k170_open_flush k170_replay_refusal u1_refusal_error put_window_callers_ok put_window_callers_fail \
put_window_callers_retired put_window_callers_drain put_window_callers_nomem put_window_callers_fetch \
put_window_callers_fetch_retired data_commit put_ticket_batch read_sites_report k122_flush_direct k122_report_loop"
    step tsan env EFS_SAN_ONLY="$common waiter_cut_gating waiter_cut_ticket_src" EFS_SAN_LOGDIR="$L/san-tsan" bash tests/sanitizer_check.sh tsan
    step asan env EFS_SAN_ONLY="$common client_memory append_cohort inode_lock_stripes report_snapshot_locks identified_resolve report_resolve" EFS_SAN_LOGDIR="$L/san-asan" bash tests/sanitizer_check.sh asan
    for kind in "plain 400 EFS_PLAIN=1" "tsan 80 EFS_TEST_TSAN=1" "asan 80 EFS_TEST_SANITIZE=1 EFS_SANITIZE=1"; do
        set -- $kind; k=$1 n=$2; shift 2; mkdir -p "$L/loop-$k"
        step loop-$k env TSAN_OPTIONS="halt_on_error=1 detect_deadlocks=0 exitcode=66" "$@" bash -c \
            "f=\$(seq 1 $n | xargs -P 16 -I{} sh -c 'python3 tests/test_k171_append_identity.py >$L/loop-$k/{}.log 2>&1 || echo FAILED {}' | wc -l); echo runs $n passes \$(grep -l PASS $L/loop-$k/*.log | wc -l) failures \$f; [ \$f -eq 0 ]"
    done
    ;;
mounted)
    for t in k137_shared_append k137_foreign_hold k129_idle_appender k129_dead_appender k142_ordered_wait; do
        mounted $t python3 tests/test_$t.py
    done
    mounted k114_false_cut python3 tests/test_k114_false_cut.py append
    for t in k188_flush_after_truncate k192_mknod_burst k171_close_slow_put k33_bookkeeping k33_interrupt \
        k35_fsync_degraded k110_barrier_history; do
        mounted $t python3 tests/test_$t.py
    done
    for c in rewrite cut; do mounted k188_held_append-$c python3 tests/test_k188_held_append.py $c; done
    mounted k188_held_append-k194 python3 tests/test_k188_held_append.py open closed stale-cut lost relen held
    mounted k191_late_reserve python3 tests/test_k191_late_reserve.py
    mounted k191_failed_append python3 tests/test_k191_failed_append.py
    for m in same control two delta two-delta; do mounted k122_late-$m python3 tests/test_k122_late_report.py $m; done
    for m in whole 4k-same 4k-disjoint multi8 multi2; do
        a=$m; [ $m = whole ] && a=; mounted k122_chunk-$m python3 tests/test_k122_same_chunk.py $a
    done
    for m in commit report reportrewrite; do
        mounted k106_inflight-$m env K106_EXPECT_VERDICTS=2 python3 tests/test_k106_inflight_live.py $m
    done
    mounted k106_halt_fsync python3 tests/test_k106_halt_fsync_live.py
    for p in grow-a grow-b full; do mounted b_geometry-$p env EFS_B_PHASES=$p python3 tests/test_b_geometry.py; done
    mounted k176_full_store python3 tests/test_k176_full_store.py
    mounted k193_kind_errnos python3 tests/test_k193_kind_errnos.py
    mounted k189_name_matrix python3 tests/test_k189_name_matrix.py root nested --families-ab
    mounted decoder_refusal python3 tests/test_decoder_refusal.py
    for t in mount_silent_member k187_held_read_grow k195_read_unflushed_truncate read_own_bytes; do
        mounted $t python3 tests/test_$t.py
    done
    # U1 waits for a fault hook, so it runs last, on the tree rebuilt with -DEFS_FAULTS=1.
    step u1-build make -B -j16 EFS_GIT_ID="$C" EXTRA_DEFS=-DEFS_FAULTS=1 efs-fuse efs-mgmt tests/faults/efsd
    sha256sum efs-fuse efs-mgmt tests/faults/efsd >"$L/binaries-u1.sha256"
    i=0
    for flag in "" --zero --restart; do
        i=$((i + 1))
        mounted u1-$i python3 tests/test_u1_flush_direct_mounted.py --work "$TMPDIR/efs-U1-$tree-$i" --out "$L/u1-$i-out" --source-id "$C" $flag
    done
    ;;
*) echo "part: unit or mounted" >&2; exit 2 ;;
esac
echo done >"$L/done"
