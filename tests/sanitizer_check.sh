#!/bin/bash
# `make tsan-check` / `make asan-check`: the F1 concurrency and memory gates
# over a copy of the tree built with ThreadSanitizer or with
# AddressSanitizer + UndefinedBehaviorSanitizer (+ LeakSanitizer where
# ptrace allows it).
#
# Usage: bash tests/sanitizer_check.sh tsan|asan
#
# Output: one line per entry, then one verdict line.
#   PASS <name> (<seconds>s)
#   FAIL <name>: <reason> (<seconds>s)   reason = <n> ThreadSanitizer reports /
#                                        <n> AddressSanitizer errors / <n> leaks /
#                                        <n> UBSan errors / test rc / timeout
#   VERDICT: PASS|FAIL (<n> run, <f> failed, <s>s)
# Exit: 0 PASS, 1 FAIL, 3 NOTRUN (the compiler cannot build or run a
# sanitized program: runtime missing), 2 usage error. A sanitizer report in
# any process of an entry (unit binary, Python harness binary, efsd,
# efs-fuse, efs-mgmt) fails that entry: every report is written through
# log_path to its own file, so nothing is lost in a daemon's log. No entry
# PASSes without the sanitized tree having been built in this run (or
# EFS_SAN_BUILD naming one), and the gate never exits 0 without a run.
#
# Environment:
#   EFS_SAN_ONLY      space-separated names to run (default: whole list)
#   EFS_SAN_LIST      file with "name|command" lines replacing the list,
#                     run in place without a build, EFS_SAN_BUILD refused (tests/test_sanitizer_gate.py)
#   EFS_SAN_BUILD     an existing tree already built with this mode's flags
#                     (skips the copy and build; for reruns)
#   EFS_SAN_TIMEOUT   per-entry timeout in seconds (default 3600)
#   EFS_SAN_LOGDIR    where reports and the build go (default: fresh under
#                     $TMPDIR, deleted on PASS, kept on FAIL), with entry
#                     output and report files under entries-* per run
#   TMPDIR            parent of isolated entry scratch (retained on failure)
#   EFS_SAN_JOBS      build parallelism (default nproc)
#   EFS_SAN_RUN_JOBS  audited entry parallelism: 2 (default) or 1 (serial)
#   EFS_TEST_HARNESS_CACHE  cache directory override (empty disables reuse)
#   CC                compiler (default gcc as the Makefile)
#
# Commands may start with VAR=value words (environment for that entry). A
# command whose program ends in .py runs under python3 with the harness
# variables set: EFS_TEST_TSAN=1 (tsan) or EFS_TEST_SANITIZE=1 and
# EFS_SANITIZE=1 (asan), which the Python-driven C harnesses read
# (tests/sanitize_env.py and the older per-test switches), and the
# Makefile-built binaries they link or start come from the sanitized tree.
set -u
HERE="$(cd "$(dirname "$0")/.." && pwd)"
cd "$HERE" || exit 2
MODE="${1:-}"
case "$MODE" in tsan|asan) ;; *) echo "usage: $0 tsan|asan" >&2; exit 2;; esac

CC="${CC:-gcc}"
TIMEOUT="${EFS_SAN_TIMEOUT:-3600}"
TO=()
if command -v timeout >/dev/null 2>&1; then TO=(timeout -k 10 "$TIMEOUT"); fi   # absent on macOS
LOGDIR="${EFS_SAN_LOGDIR:-}"
if [ -z "$LOGDIR" ]; then
    LOGDIR="$(mktemp -d "${TMPDIR:-/tmp}/efs-$MODE-check.XXXXXX")" || exit 2
    OWN_LOGDIR=1
else
    mkdir -p "$LOGDIR" || exit 2
    OWN_LOGDIR=0
fi
LOGDIR="$(cd "$LOGDIR" && pwd)" || exit 2

case "$MODE" in
tsan)
    SAN_CFLAGS="-fsanitize=thread"
    SAN_LDFLAGS="-fsanitize=thread"
    # gcc diagnoses atomic_thread_fence under TSan (W138); the Makefile has
    # no -Werror, so the build only warns. Keep -O3 -g from CFLAGS.
    ;;
asan)
    # Baseline ISA, as the leak gate: with -march=native on an AVX-512 host
    # gcc emits 64-byte-aligned vector stack accesses (BLAKE3's make_output
    # and compress_subtree_to_parent_node), and ASan's fake stack for
    # detect_stack_use_after_return does not give that alignment, so every
    # hashing binary died with SEGV at a wild address (xorinox, gcc 14.3).
    # EFS_SAN_ARCH overrides; an empty value keeps the Makefile's -march.
    case "$(uname -m)" in
        aarch64|arm64) arch_default="-march=armv8.2-a -mtune=generic" ;;
        x86_64)        arch_default="-march=x86-64-v3 -mtune=generic" ;;
        *)             arch_default="" ;;
    esac
    SAN_CFLAGS="-fsanitize=address,undefined -fno-omit-frame-pointer ${EFS_SAN_ARCH-$arch_default}"
    SAN_LDFLAGS="-fsanitize=address,undefined"
    # LeakSanitizer runs where it exists (Linux; it needs ptrace_scope < 2).
    case "$(uname -s)" in Linux) LSAN="detect_leaks=1" ;; *) LSAN="" ;; esac
    ;;
esac

# Toolchain probe: a sanitized program must build and run, or the gate is
# NOTRUN (exit 3), never a pass. The probe has a thread so a missing
# libtsan/libasan runtime shows at link or at start.
probe="$LOGDIR/probe"
cat >"$probe.c" <<'PEOF'
#include <pthread.h>
#include <stdlib.h>
static void *t(void *a) { return a; }
int main(void) { pthread_t th; char *p = malloc(8); if (!p) return 2;
    if (pthread_create(&th, 0, t, p)) return 3; pthread_join(th, 0); free(p); return 0; }
PEOF
if ! $CC -g -O1 $SAN_LDFLAGS -pthread "$probe.c" -o "$probe" >"$probe.log" 2>&1 || ! "$probe" >>"$probe.log" 2>&1; then
    echo "NOTRUN: $MODE runtime missing ($CC $SAN_LDFLAGS cannot build or run a program; $probe.log)"
    exit 3
fi

default_list_tsan() {
cat <<'LEOF'
k383_recovery_forward|tests/test_k383_recovery_forward.py
kv_mem_batch_work|tests/test_kv_mem_batch_work.py
deferred_close_route|tests/test_deferred_close_route.py
# KV: the W126 reader/writer/peek stress, the LSM (flush, compaction, peeks,
# the reader gate), the KV snapshot tail; Raft store and reclaim threads.
telemetry|tests/test_telemetry
# K471: the pause after a failed copy, written by jobs side by side while the pass reads it.
k471_pack_backoff|tests/test_k471_pack_backoff.py
k675_poll|tests/test_k675_poll.py
kv_lsm_concurrent|tests/test_kv_lsm_concurrent 4
kv_lsm|tests/test_kv_lsm
# W123 ports: MANIFEST order at load; a real fold and flush overlap through SIGKILL and reopen.
kv_manifest_order|tests/test_kv_manifest_order
kv_fold_reopen|tests/test_kv_fold_reopen
kv_reader_gate|tests/test_kv_reader_gate
raft_store|tests/test_raft_store
wal_failed_halt|tests/test_wal_failed_halt
wal_failed_three|tests/test_wal_failed_three
# Task EM: sequence binaries whose stores start KV compactor threads.
meta_apply|tests/test_meta_apply
append_transaction|tests/test_append_transaction
session|tests/test_session
reclaim|tests/test_reclaim
reclaim_inode_proof|tests/test_reclaim --inode-proof-lock
reclaim_segment_proof|tests/test_reclaim --segment-proof-lock
k546_hidden_row|tests/test_k546_hidden_row.py
k546_row_serve|tests/test_k546_row_serve.py
k546_resolve_between|tests/test_k546_resolve_between.py
k546_hidden_store|tests/test_k546_hidden_store.py
k546_segment_absent|tests/test_k546_segment_absent.py
k546_undecided_waits|tests/test_k546_undecided_waits.py
k545_halted_member|tests/test_k545_halted_member.py
k545_attach_fail_reader|tests/test_k545_attach_fail_reader.py
query_disk_io|tests/test_query_disk_io
query_dirty_ascending|tests/test_query_disk_io dirty-ascending
query_dirty_descending|tests/test_query_disk_io dirty-descending
query_dirty_mixed|tests/test_query_disk_io dirty-mixed
query_dirty_deep|tests/test_query_disk_io dirty-deep
query_delta|EFS_QUERY_DELTA_PARENTS=64 EFS_QUERY_DELTA_LANES=1 EFS_QUERY_DELTA_MULTI_LANES=1 tests/test_query_delta
# Client write path (data commit workers) and the member view readers.
data_commit|tests/test_data_commit
k490_lost_copy|tests/test_k490_lost_copy
member_view|tests/test_member_view
# Task DM: the real write-back pool (workers, drains, stop) through writeback.h.
wb_interface|tests/test_wb_interface
# Task EB: the real open-reference table (rows, retained closes, the retry pass) through open.h.
open_interface|tests/test_open_interface
# Task EC: the real .find result cache (per-caller results, slots, byte budget, fetch limit) through find_res.h.
find_res_interface|tests/test_find_res_interface
# Task U1: the real PUT window (counts, bounded wait, many inodes, concurrent churn) through put_window.h.
put_window_interface|tests/test_put_window_interface
u1_owned_write|tests/test_u1_owned_write.py
# K585: the PUT placed again when hard failures leave it under two acknowledgements.
k585_replace_below|tests/test_k585_replace_below_quorum.py
# K595: the send loop over real sockets.
k595_send_poll|tests/test_k595_send_poll.py
u1_refusal_error|tests/test_u1_refusal_error.py
# Task V3: the real group view (publish, coherent reader race, predicates, wait bracket) through group_view.h.
group_view_interface|tests/test_group_view
# K205: live daemons; a publish on one thread shuts the socket another thread's forward is receiving on.
k205_forward_cut_live|tests/test_k205_forward_cut.py
k204_pin_finish_live|tests/test_k204_pin_finish.py
k280_same_size_truncate_live|tests/test_k280_same_size_truncate.py
k204_own_marks_live|tests/test_k204_own_marks.py
# Task V4: the real read-proof owner (admission, request, wait, leadership loss) through read_proof.h.
read_proof_interface|tests/test_read_proof
read_proof_shutdown|tests/test_read_proof_shutdown.py
k379_trunc_unhosted|tests/test_k379_trunc_unhosted.py
k_trunc_pick|tests/test_k_trunc_pick.py
statfs_refresh_order|tests/test_statfs_refresh_order.py
k381_stage_hint_unhosted|tests/test_k381_stage_hint_unhosted.py
# Task V1: every exit of a flusher closes its PUT window (real put_window.c, stubbed cache).
put_window_callers_ok|tests/test_put_window_callers.py ok
put_window_callers_fail|tests/test_put_window_callers.py fail
put_window_callers_retired|tests/test_put_window_callers.py retired
put_window_callers_drain|tests/test_put_window_callers.py drain
put_window_callers_nomem|tests/test_put_window_callers.py nomem
put_window_callers_fetch|tests/test_put_window_callers.py fetch
put_window_callers_fetch_retired|tests/test_put_window_callers.py fetch_retired
put_window_callers_exits|tests/test_put_window_callers.py exits
put_window_callers_recall|tests/test_put_window_callers.py recall
# K250: the slot flush's failed PUT where its cache node moved or was dropped (real flush and drop code).
slot_flush_node_move|tests/test_slot_flush_node_move.py
slot_flush_node_move_third|tests/test_slot_flush_node_move.py moved_third
# K249: fsync()/close() beside other flushers whose PUTs fail (real flush rounds and put_window.c).
flush_foreign_put_fail|tests/test_flush_foreign_put_fail.py
flush_foreign_put_fail_stall|tests/test_flush_foreign_put_fail.py I J
flush_foreign_put_fail_own|tests/test_flush_foreign_put_fail.py own
# Harnesses that build their own TSan binary (W138 rules: run or fail).
apply_ring|tests/test_apply_ring.py
session_latch|tests/test_session_latch_tsan.py
# K387: concurrent PUT checkouts against the real pool.
k387_checkout_order|tests/test_k387_checkout_order.py
# K170: the real bufpool and write admission under drain-scratch exhaustion (the tests build with -Wno-tsan: the fences are K153's).
k170_drain_scratch|tests/test_k170_drain_scratch.py
k170_open_flush|tests/test_k170_open_flush.py
k226_record_lock_release|tests/test_k226_record_lock_release.py
k170_replay_refusal|tests/test_k170_replay_refusal.py
write_gate_refusal|tests/test_write_gate_refusal.py
# K171: the progress waits and the FIFO lock (stepped clock, then real threads).
k171_progress|tests/test_k171_progress.py
# K263: concurrent paired read views (known-size table and pair count).
k263_read_pair|tests/test_read_refs_window.py
# K264: concurrent lanes of the decoded cache, placement and body reuse.
k264_rdcache|tests/test_rdcache_steal.py
# K401: several threads noting reads on one open file's cursors.
k401_prefetch|tests/test_k401_prefetch.py
k401_stale_image|tests/test_k401_stale_image.py
# K262: read() against write() spans of one mount.
k262_rw_span|tests/test_k262_rw_span.py
# K473: read() beside PUT windows that never stop opening.
k473_read_path|tests/test_k473_read_path.py
k171_ticket_wait|tests/test_k171_ticket_wait.py
k171_report_wait|tests/test_k171_report_wait.py
k257_rolling_flush|tests/test_k257_rolling_flush.py
k274_skip_flush_read|tests/test_k274_skip_flush_read.py
k274_lazy_load|tests/test_k274_lazy_load.py
# K474: the own-byte record; the bound unit runs one write()'s workers against the real pool at once.
k474_uncond_rule|tests/test_k474_uncond_rule.py
k474_base_lost_unit|tests/test_k474_base_lost_unit.py
k474_race_unit|tests/test_k474_race_unit.py
k474_model_unit|tests/test_k474_model_unit.py
k474_nomem_unit|tests/test_k474_nomem_unit.py
k474_bound_unit|tests/test_k474_bound_unit.py
k171_setattr_wait|tests/test_k171_setattr_wait.py
k465_read_cap|tests/test_k465_read_cap.py
readdir_large|tests/test_readdir_large.py
k518_lock_window|tests/test_k518_lock_window.py
k150_collector|tests/test_k150_collector.py
open_lease|tests/test_open_lease.py
k470_open_real|tests/test_k470_open_real.py
k410_setattr_busy|tests/test_k410_setattr_busy.py
k510_open_trunc|tests/test_k510_open_trunc_behaviour.py
k510_truncate_caller|tests/test_k510_truncate_caller.py
k510_stale_resize|tests/test_k510_stale_resize_loop.py
k165_report_wait|tests/test_k165_report_wait.py
k171_fixture_barrier|tests/test_k171_fixture_barrier.py
k171_unit_gate|tests/test_k171_unit_gate.py
k171_reclaim_count|tests/test_k171_reclaim_count.py
append_lock_per_inode|tests/test_append_lock_per_inode.py
k171_append_handoff|tests/test_k171_append_handoff.py
k171_append_identity|tests/test_k171_append_identity.py
k191_owed_abandon|tests/test_k191_owed_abandon.py
k191_one_file|tests/test_k191_one_file.py
k171_commit_wait|tests/test_k171_commit_wait.py
put_sync_commit_roots|tests/test_put_sync_commit_roots.py
k171_buffer_admission|tests/test_k171_buffer_admission.py
replay_fan_budget|tests/test_replay_fan_budget.py
heartbeat_shutdown|tests/test_heartbeat_shutdown.py
d173_boundary|tests/live/d173_boundary.py
d173_store_gc|tests/test_store_gc
d173_salt|tests/live/d173_salt_retry.py
d173_status|tests/test_d173_lifecycle.py
d173_data_gate|tests/test_d173_data_gate
d173_inspect|tests/live/d173_inspect.py --check-reader
startup_signal|tests/test_startup_signal.py
# K423: the heartbeat thread's usage HELLO under a real quota crossing (mounted burst, three members).
k423_burst_space|tests/test_k423_burst_space.py
# E2 parallel revoke, W155 receipt table, K32 ticket batches on the TSan libefs.a.
revoke_parallel|tests/test_session_revoke_parallel.py
receipt_table|tests/test_w155_receipt_table.py
put_ticket_batch|tests/test_put_ticket_batch.py
# K109: the storage fence's detached per-member workers (counting rule, slow member).
storage_fence_members|tests/test_storage_fence_members.py
# K133: the collector round's member-call threads; the seal against a PUT holding the stripe mutex.
put_orphan|tests/test_put_orphan
put_seq_floor|tests/test_put_seq_floor
waiter_cut_halted|tests/test_node_waiter_cut.py halted
waiter_cut_slow|tests/test_node_waiter_cut.py slow
waiter_cut_two|tests/test_node_waiter_cut.py two
waiter_cut_noreply|tests/test_node_waiter_cut.py noreply
waiter_cut_deadline|tests/test_node_waiter_cut.py deadline
waiter_cut_race|tests/test_node_waiter_cut.py race
waiter_cut_gating|tests/test_node_waiter_cut.py gating
waiter_cut_dial_closed|tests/test_node_waiter_cut.py dial_closed
waiter_cut_dial_closed_wait|tests/test_node_waiter_cut.py dial_closed_wait
waiter_cut_dial_closed_helper_held|tests/test_node_waiter_cut.py dial_closed_helper_held
waiter_cut_dial_closed_says|tests/test_node_waiter_cut.py dial_closed_says
waiter_cut_dial_closed_once|tests/test_node_waiter_cut.py dial_closed_once
k387_oneshot|tests/test_k387_oneshot.py
waiter_cut_dial_closed_reset|tests/test_node_waiter_cut.py dial_closed_reset
waiter_cut_dial_closed_held|tests/test_node_waiter_cut.py dial_closed_held
waiter_cut_dial_closed_dies|tests/test_node_waiter_cut.py dial_closed_dies
waiter_cut_dial_closed_silent|tests/test_node_waiter_cut.py dial_closed_silent
waiter_cut_dial_closed_two|tests/test_node_waiter_cut.py dial_closed_two
waiter_cut_dial_closed_ends|tests/test_node_waiter_cut.py dial_closed_ends
waiter_cut_full_flush|tests/test_node_waiter_cut.py full_flush
# K387: the PUT loop with two members at their connection cap: it waits and succeeds.
put_retry_two_full|tests/test_put_retry_budget.py two_full
put_retry_two_full_held|tests/test_put_retry_budget.py two_full_held
put_retry_one_down_one_full|tests/test_put_retry_budget.py one_down_one_full
read_sites_getchunks|tests/test_k114_read_sites.py getchunks
read_sites_query|tests/test_k114_read_sites.py query
read_sites_pinned|tests/test_k114_read_sites.py pinned
read_sites_report|tests/test_k114_read_sites.py report
read_sites_mkdir|tests/test_k114_read_sites.py mkdir
read_sites_bounded|tests/test_k114_read_sites.py bounded
waiter_cut_ticket_halted|tests/test_node_waiter_cut.py ticket_halted
waiter_cut_ticket_slow|tests/test_node_waiter_cut.py ticket_slow
waiter_cut_ticket_src|tests/test_node_waiter_cut.py ticket_src
waiter_cut_rdma|tests/test_node_waiter_cut.py rdma
# Daemons: K36 recovery thread, K37 segment rebuild and audit, and the
# client read and write paths through efs-fuse under load (D4, short), and
# the K38 swept-hint STALE replay through efs-fuse, and the K88 per-chunk
# CAS hints through the library writer, and the K96 STATUS slot class
# under 24 concurrent library writers.
k36_recovery|tests/test_k36_recovery.py
k36_segment_recovery|tests/test_k36_segment_recovery.py
k110_barrier_history|tests/test_k110_barrier_history.py
# Concurrent repeated raft-mkfs on a formed cluster: what the formation shares between request and member threads.
mkfs_salt_race|tests/test_mkfs_salt_race.py
k37_segment_rebuild|tests/test_k37_segment_rebuild.py
d4_progress|EFS_D4_LOAD_S=60 EFS_D4_THREADS=4 tests/test_d4_progress.py
k38_swept_hint_live|tests/test_k38_swept_hint_live.py
# K190: no refused base after a truncate removed the row (real daemons).
k190_swept_base_live|tests/test_k190_swept_base_live.py
k88_chunk_hints_live|tests/test_k88_chunk_hints_live.py
k96_status_slots_live|K96_ROUNDS=1 tests/test_k96_status_slots_live.py
# K109: a clean unmount past a stalled member (detached fence workers in a live daemon).
k109_stalled_member|tests/test_k109_stalled_member_unmount.py
# K106: the accept-starved flag (listener thread) and the pump's hand-over (raft host).
k106_accept_starved|tests/test_k106_accept_starved.py
# K93: F14 (16 members, a refused 17th joiner): the rejoin thread's HELLO
# reads the member-store identity while members learn new revisions.
member_limit|tests/test_member_limit.py
# AB/AE: pump diagnostics through the reporter, blocked sink, role events, unmount.
pump_logging|tests/test_pump_logging.py
k122_flush_direct|tests/test_k122_flush_direct.py
k122_report_loop|tests/test_k122_report_loop.py
pub_units|tests/test_pub_units.py
pressure_notifications|tests/test_pressure_notifications.py
k208_epoch_wait|tests/test_k208_epoch_wait.py
# K224: table readers against a writer that grows the table.
k224_table_race|tests/test_k224_table_race.py
k211_turn|tests/test_k211_turn.py
k338_hidden_write|tests/test_k338_hidden_write.py
# K343: TSan must still report a locked TSD destructor run by a cancelled worker; tests/tsan.supp covers credit_destroy.
tsan_tsd_destructor|tests/test_tsan_tsd_destructor.py
k190_wave|tests/test_k190_wave.py none
k190_wave_park|tests/test_k190_wave.py park
k190_split_live|tests/test_k190_split.py split-live
k190_split_stale|tests/test_k190_split.py stale-live
# K79: SIGTERM with stderr a full pipe exits rc 0 within the stop bound.
stop_blocked_stderr|tests/test_stop_blocked_stderr.py
# K446: fenced mount refuses every session-owned mutation and latches (the refused call sets the fenced latch).
k005_fence|tests/test_k005_fenced_mutations.py
snap_import_host|tests/test_snap_import_host
snap_cut_unsynced|tests/test_snap_cut_unsynced
snap_offered_unsynced|tests/test_snap_offered_unsynced
snap_import_pump|tests/test_snap_import_pump
k664_import_stamp|tests/test_k664_import_stamp
k500_base_label|tests/test_k500_base_label.py
# K485: a reader's pull beside this mount's commit, both on the row floors.
k485_row_floor|tests/test_k485_late_row.py floor-race
# K560: a second thread's pull held while read() runs.
stale_pull_order|tests/test_stale_pull_order.py
# K344: the store's proof and durability cases (threaded sync roots).
store_durability|tests/test_store_durability
LEOF
}

default_list_asan() {
cat <<'LEOF'
k383_recovery_forward|tests/test_k383_recovery_forward.py
txn_retire|tests/test_txn_retire
kv_mem_batch_work|tests/test_kv_mem_batch_work.py
deferred_close_route|tests/test_deferred_close_route.py
# E7: every full-size dirty topology on the instrumented query builder.
query_dirty_ascending|tests/test_query_disk_io dirty-ascending
query_dirty_descending|tests/test_query_disk_io dirty-descending
query_dirty_mixed|tests/test_query_disk_io dirty-mixed
query_dirty_deep|tests/test_query_disk_io dirty-deep
# The four tests that always built an ASan binary of their own.
readindex_pair|tests/test_readindex_pair.py
raft_ack_window|tests/test_raft_ack_window.py
host_outbox|tests/test_host_outbox.py
heartbeat_shutdown|tests/test_heartbeat_shutdown.py
d173_boundary|tests/live/d173_boundary.py
d173_store_gc|tests/test_store_gc
d173_salt|tests/live/d173_salt_retry.py
d173_status|tests/test_d173_lifecycle.py
d173_data_gate|tests/test_d173_data_gate
d173_inspect|tests/live/d173_inspect.py --check-reader
startup_signal|tests/test_startup_signal.py
reclaim_inode_proof|tests/test_reclaim --inode-proof-lock
reclaim_segment_proof|tests/test_reclaim --segment-proof-lock
k546_hidden_row|tests/test_k546_hidden_row.py
k546_row_serve|tests/test_k546_row_serve.py
k675_poll|tests/test_k675_poll.py
k546_resolve_between|tests/test_k546_resolve_between.py
k546_hidden_store|tests/test_k546_hidden_store.py
k546_segment_absent|tests/test_k546_segment_absent.py
k546_undecided_waits|tests/test_k546_undecided_waits.py
k545_halted_member|tests/test_k545_halted_member.py
k545_attach_fail_reader|tests/test_k545_attach_fail_reader.py
rdma_handler_alignment|tests/test_rdma_handler_alignment.py
stage_evict_lru|tests/test_stage_evict_lru.py
# Harnesses with an ASan switch (EFS_TEST_SANITIZE / EFS_SANITIZE / --sanitize).
address_parser|tests/test_address_parser.py --sanitize
rollup_budget|tests/test_rollup_budget.py --sanitize
rollup_allocation_failure|tests/test_rollup_allocation_failure.py --sanitize
client_memory|tests/test_client_memory.py --sanitize
append_cohort|tests/test_append_cohort.py
applied_interval|tests/test_applied_interval.py
checkpoint_worker|tests/test_checkpoint_worker.py
cursor_checkpoint|tests/test_cursor_checkpoint.py
host_inbox|tests/test_host_inbox.py
inode_lock_stripes|tests/test_inode_lock_stripes.py
append_lock_per_inode|tests/test_append_lock_per_inode.py
k206_namespace_size|tests/test_k206_namespace_size.py
k224_table_race|tests/test_k224_table_race.py
k211_turn|tests/test_k211_turn.py
k338_hidden_write|tests/test_k338_hidden_write.py
k190_wave|tests/test_k190_wave.py none
k190_wave_park|tests/test_k190_wave.py park
k190_split_live|tests/test_k190_split.py split-live
k190_split_stale|tests/test_k190_split.py stale-live
opendir_authority_errno|tests/test_opendir_authority_errno.py
permission_groups|tests/test_permission_groups.py
recorder_start|tests/test_recorder_start.py
session_combined_group|tests/test_session_combined_group.py
k122_flush_direct|tests/test_k122_flush_direct.py
k122_report_loop|tests/test_k122_report_loop.py
pub_units|tests/test_pub_units.py
pressure_notifications|tests/test_pressure_notifications.py
k208_epoch_wait|tests/test_k208_epoch_wait.py
report_snapshot_locks|tests/test_report_snapshot_locks.py
resolver_deadline|tests/test_resolver_deadline.py
receipt_table|tests/test_w155_receipt_table.py
identified_resolve|tests/test_w155_identified_resolve.py
report_resolve|tests/test_w155_report_resolve.py
revoke_parallel|tests/test_session_revoke_parallel.py
put_ticket_batch|tests/test_put_ticket_batch.py
# K109: the storage fence's detached per-member workers (counting rule, slow member).
storage_fence_members|tests/test_storage_fence_members.py
# New parsers and decoders: the K33 membership record and discovery
# datagrams, the member view, the fragment record, small and packed
# segments and their reader, the pack ledger, append receipts, put tickets
# and orphans, the client data commit, the retained-namespace audit, wire.
membership|tests/test_membership
member_view|tests/test_member_view
# Task DM: the real write-back pool (workers, drains, stop) through writeback.h.
wb_interface|tests/test_wb_interface
# Task EB: the real open-reference table (rows, retained closes, the retry pass) through open.h.
open_interface|tests/test_open_interface
# Task EC: the real .find result cache (per-caller results, slots, byte budget, fetch limit) through find_res.h.
find_res_interface|tests/test_find_res_interface
# Task U1: the real PUT window (counts, bounded wait, many inodes, concurrent churn) through put_window.h.
put_window_interface|tests/test_put_window_interface
u1_owned_write|tests/test_u1_owned_write.py
# K585: the PUT placed again when hard failures leave it under two acknowledgements.
k585_replace_below|tests/test_k585_replace_below_quorum.py
# K595: the send loop over real sockets.
k595_send_poll|tests/test_k595_send_poll.py
# K170: the real bufpool and write admission under drain-scratch exhaustion (16 writers).
k170_drain_scratch|tests/test_k170_drain_scratch.py
k170_open_flush|tests/test_k170_open_flush.py
k226_record_lock_release|tests/test_k226_record_lock_release.py
k170_replay_refusal|tests/test_k170_replay_refusal.py
write_gate_refusal|tests/test_write_gate_refusal.py
# K171: the progress waits and the FIFO lock (stepped clock, then real threads).
k171_progress|tests/test_k171_progress.py
# K262: read() against write() spans of one mount.
k262_rw_span|tests/test_k262_rw_span.py
# K473: read() beside PUT windows that never stop opening.
k473_read_path|tests/test_k473_read_path.py
# K560: a second thread's pull held while read() runs.
stale_pull_order|tests/test_stale_pull_order.py
k171_ticket_wait|tests/test_k171_ticket_wait.py
k171_report_wait|tests/test_k171_report_wait.py
k257_rolling_flush|tests/test_k257_rolling_flush.py
k274_skip_flush_read|tests/test_k274_skip_flush_read.py
k274_lazy_load|tests/test_k274_lazy_load.py
# K474: the own-byte record; the bound unit runs one write()'s workers against the real pool at once.
k474_uncond_rule|tests/test_k474_uncond_rule.py
k474_base_lost_unit|tests/test_k474_base_lost_unit.py
k474_race_unit|tests/test_k474_race_unit.py
k474_model_unit|tests/test_k474_model_unit.py
k474_nomem_unit|tests/test_k474_nomem_unit.py
k474_bound_unit|tests/test_k474_bound_unit.py
k171_setattr_wait|tests/test_k171_setattr_wait.py
k465_read_cap|tests/test_k465_read_cap.py
readdir_large|tests/test_readdir_large.py
k518_lock_window|tests/test_k518_lock_window.py
k150_collector|tests/test_k150_collector.py
open_lease|tests/test_open_lease.py
k470_open_real|tests/test_k470_open_real.py
k410_setattr_busy|tests/test_k410_setattr_busy.py
k510_open_trunc|tests/test_k510_open_trunc_behaviour.py
k510_truncate_caller|tests/test_k510_truncate_caller.py
k510_stale_resize|tests/test_k510_stale_resize_loop.py
k165_report_wait|tests/test_k165_report_wait.py
k171_fixture_barrier|tests/test_k171_fixture_barrier.py
k171_unit_gate|tests/test_k171_unit_gate.py
k171_reclaim_count|tests/test_k171_reclaim_count.py
k171_append_handoff|tests/test_k171_append_handoff.py
k171_append_identity|tests/test_k171_append_identity.py
k191_owed_abandon|tests/test_k191_owed_abandon.py
k191_one_file|tests/test_k191_one_file.py
k171_commit_wait|tests/test_k171_commit_wait.py
put_sync_commit_roots|tests/test_put_sync_commit_roots.py
k171_buffer_admission|tests/test_k171_buffer_admission.py
replay_fan_budget|tests/test_replay_fan_budget.py
u1_refusal_error|tests/test_u1_refusal_error.py
# Task V3: the real group view (publish, coherent reader race, predicates, wait bracket) through group_view.h.
group_view_interface|tests/test_group_view
# K205: live daemons; a publish on one thread shuts the socket another thread's forward is receiving on.
k205_forward_cut_live|tests/test_k205_forward_cut.py
k204_pin_finish_live|tests/test_k204_pin_finish.py
k280_same_size_truncate_live|tests/test_k280_same_size_truncate.py
k204_own_marks_live|tests/test_k204_own_marks.py
# Task V4: the real read-proof owner (admission, request, wait, leadership loss) through read_proof.h.
read_proof_interface|tests/test_read_proof
read_proof_shutdown|tests/test_read_proof_shutdown.py
k379_trunc_unhosted|tests/test_k379_trunc_unhosted.py
k_trunc_pick|tests/test_k_trunc_pick.py
statfs_refresh_order|tests/test_statfs_refresh_order.py
k381_stage_hint_unhosted|tests/test_k381_stage_hint_unhosted.py
# Task V1: every exit of a flusher closes its PUT window (real put_window.c, stubbed cache).
put_window_callers_ok|tests/test_put_window_callers.py ok
put_window_callers_fail|tests/test_put_window_callers.py fail
put_window_callers_retired|tests/test_put_window_callers.py retired
put_window_callers_drain|tests/test_put_window_callers.py drain
put_window_callers_nomem|tests/test_put_window_callers.py nomem
put_window_callers_fetch|tests/test_put_window_callers.py fetch
put_window_callers_fetch_retired|tests/test_put_window_callers.py fetch_retired
put_window_callers_exits|tests/test_put_window_callers.py exits
put_window_callers_recall|tests/test_put_window_callers.py recall
# K250: the slot flush's failed PUT where its cache node moved or was dropped (real flush and drop code).
slot_flush_node_move|tests/test_slot_flush_node_move.py
slot_flush_node_move_third|tests/test_slot_flush_node_move.py moved_third
# K249: fsync()/close() beside other flushers whose PUTs fail (real flush rounds and put_window.c).
flush_foreign_put_fail|tests/test_flush_foreign_put_fail.py
flush_foreign_put_fail_stall|tests/test_flush_foreign_put_fail.py I J
flush_foreign_put_fail_own|tests/test_flush_foreign_put_fail.py own
frag_record|tests/test_frag_record
fragment_layout|tests/test_fragment_layout
small_segment|tests/test_small_segment
packed_segment|tests/test_packed_segment
packed_reader|tests/test_packed_reader
pack_ledger|tests/test_pack_ledger
pack_ledger_recovery|tests/test_pack_ledger_recovery
append_receipt|tests/test_append_receipt
put_ticket|tests/test_put_ticket
put_orphan|tests/test_put_orphan
put_orphan_server|tests/test_put_orphan_server
put_seq_floor|tests/test_put_seq_floor
data_commit|tests/test_data_commit
k490_lost_copy|tests/test_k490_lost_copy
retained_namespace_audit|tests/test_retained_namespace_audit
wire|tests/test_wire
kv_lsm|tests/test_kv_lsm
# W123 ports: MANIFEST order at load; a real fold and flush overlap through SIGKILL and reopen.
kv_manifest_order|tests/test_kv_manifest_order
kv_fold_reopen|tests/test_kv_fold_reopen
kv_manifest_open|tests/test_kv_manifest_open
kv_snap_import|tests/test_kv_snap_import
snap_import_host|tests/test_snap_import_host
snap_cut_unsynced|tests/test_snap_cut_unsynced
snap_offered_unsynced|tests/test_snap_offered_unsynced
snap_import_pump|tests/test_snap_import_pump
k664_import_stamp|tests/test_k664_import_stamp
raft|tests/test_raft
wal_failed_halt|tests/test_wal_failed_halt
wal_failed_three|tests/test_wal_failed_three
# Task EM: the other sequence binaries (EG case filter; raft, sim and txn
# start no thread, so they are on this list only).
raft_store|tests/test_raft_store
meta_apply|tests/test_meta_apply
append_transaction|tests/test_append_transaction
sim|tests/test_sim
txn|tests/test_txn
session|tests/test_session
# K227: lock_cut/lock_grant keep fixed-size stack arrays sized from counts (ASan and UBSan).
lock|tests/test_lock
# Daemons: the removed-settings refusal (A6), K36 recovery scan pages, the
# K37 segment audit and rebuild, and the D4 load (efsd and efs-fuse; LSan
# at their clean exits).
env_removed|tests/test_env_removed.py
k36_recovery|tests/test_k36_recovery.py
k36_segment_recovery|tests/test_k36_segment_recovery.py
k110_barrier_history|tests/test_k110_barrier_history.py
k37_segment_rebuild|tests/test_k37_segment_rebuild.py
d4_progress|EFS_D4_LOAD_S=60 EFS_D4_THREADS=4 tests/test_d4_progress.py
# K190: rule 1's cut over the real batch and unit lists.
k190_cut|tests/test_k190_cut.py
# AB/AE: pump diagnostics through the reporter, blocked sink, role events, unmount.
pump_logging|tests/test_pump_logging.py
# K109: a clean unmount past a stalled member (detached fence workers in a live daemon).
k109_stalled_member|tests/test_k109_stalled_member_unmount.py
# K106: the accept-starved flag (listener thread) and the pump's hand-over (raft host).
k106_accept_starved|tests/test_k106_accept_starved.py
# K79: SIGTERM with stderr a full pipe exits rc 0 within the stop bound.
stop_blocked_stderr|tests/test_stop_blocked_stderr.py
k500_base_label|tests/test_k500_base_label.py
# K387: a member at its connection cap, the units under ASan too.
waiter_cut_dial_closed|tests/test_node_waiter_cut.py dial_closed
waiter_cut_dial_closed_wait|tests/test_node_waiter_cut.py dial_closed_wait
waiter_cut_dial_closed_helper_held|tests/test_node_waiter_cut.py dial_closed_helper_held
waiter_cut_dial_closed_says|tests/test_node_waiter_cut.py dial_closed_says
waiter_cut_dial_closed_once|tests/test_node_waiter_cut.py dial_closed_once
k387_oneshot|tests/test_k387_oneshot.py
waiter_cut_dial_closed_reset|tests/test_node_waiter_cut.py dial_closed_reset
waiter_cut_dial_closed_held|tests/test_node_waiter_cut.py dial_closed_held
waiter_cut_dial_closed_dies|tests/test_node_waiter_cut.py dial_closed_dies
waiter_cut_dial_closed_silent|tests/test_node_waiter_cut.py dial_closed_silent
waiter_cut_dial_closed_two|tests/test_node_waiter_cut.py dial_closed_two
waiter_cut_dial_closed_ends|tests/test_node_waiter_cut.py dial_closed_ends
waiter_cut_full_flush|tests/test_node_waiter_cut.py full_flush
put_retry_two_full|tests/test_put_retry_budget.py two_full
put_retry_two_full_held|tests/test_put_retry_budget.py two_full_held
put_retry_one_down_one_full|tests/test_put_retry_budget.py one_down_one_full
# K401: several threads noting reads on one open file's cursors.
k401_prefetch|tests/test_k401_prefetch.py
k401_stale_image|tests/test_k401_stale_image.py
# K344: the store's proof and durability cases (threaded sync roots).
store_durability|tests/test_store_durability
LEOF
}

if [ -n "${EFS_SAN_LIST:-}" ] && [ -n "${EFS_SAN_BUILD:-}" ]; then
    echo "EFS_SAN_LIST and EFS_SAN_BUILD are both set: the list runs in place, so EFS_SAN_BUILD would be ignored; unset one" >&2
    exit 2
fi
if [ -n "${EFS_SAN_LIST:-}" ]; then
    LIST="$(cat "$EFS_SAN_LIST")" || exit 2
    RUNDIR="$HERE"
else
    LIST="$(default_list_$MODE)"
    if [ -n "${EFS_SAN_BUILD:-}" ]; then
        RUNDIR="$EFS_SAN_BUILD"
        [ -x "$RUNDIR/efsd" ] && [ -x "$RUNDIR/efs-fuse" ] && [ -f "$RUNDIR/libefs.a" ] ||
            { echo "VERDICT: FAIL (EFS_SAN_BUILD=$RUNDIR has no built efsd/efs-fuse/libefs.a)"; exit 1; }
        # The named tree must carry this mode's instrumentation.
        if ! nm "$RUNDIR/efsd" 2>/dev/null | grep -q "__${MODE}_init"; then
            echo "VERDICT: FAIL (EFS_SAN_BUILD=$RUNDIR: efsd is not a $MODE build)"; exit 1
        fi
    else
        RUNDIR="$LOGDIR/build"
        t0=$(date +%s)
        mkdir -p "$RUNDIR" &&
            tar -C "$HERE" -cf - Makefile include src deps tests scripts | tar -C "$RUNDIR" -xf - &&
            make -s -C "$RUNDIR" clean >/dev/null 2>&1 &&
            make -s -C "$RUNDIR" -j"${EFS_SAN_JOBS:-$(nproc 2>/dev/null || echo 4)}" \
                CC="$CC" EXTRA_DEFS="$SAN_CFLAGS" LDFLAGS="-lpthread -lm -ldl -libverbs $SAN_LDFLAGS" \
                test-bins >"$LOGDIR/build.log" 2>&1
        brc=$?
        if [ "$brc" != 0 ]; then
            tail -20 "$LOGDIR/build.log"
            echo "VERDICT: FAIL ($MODE build failed rc=$brc; log $LOGDIR/build.log)"
            exit 1
        fi
        echo "built $MODE tree with EXTRA_DEFS='$SAN_CFLAGS' ($(( $(date +%s) - t0 ))s)"
    fi
fi
cd "$RUNDIR" || exit 2

# The supervisor owns every entry (including serial barriers) and is the
# foreground process, so a signal to this gate reaches the supervisor.
exec python3 "$HERE/tests/sanitizer_run.py" "$MODE" "$LOGDIR" "$OWN_LOGDIR" \
    "$TIMEOUT" "${LSAN:-}" ${TO[@]+"${TO[@]}"} <<<"$LIST"
