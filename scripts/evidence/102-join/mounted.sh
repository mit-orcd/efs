#!/bin/bash
# 1.0.2 join: what needs a mount and was not run on the server-only hosts (claude/102-server-join).
#   mounted.sh asan|tsan|tests|list
# Host: one that may mount (fcstor003-006, node9900, node9901, fstor007), an exact git archive of the head, deps/ in
# place. Set EFS_STORE_ROOT (run dir on the data volume), EFS_MOUNT_ROOT (the host's mount_root/<run>),
# EFS_FUSE_PREFIX (the private libfuse) and TMPDIR. "tests" runs one command line after another and prints every red.
# pump_logging and stop_blocked_stderr are not here: they ran with the unmounted lists and count as run.
set -u
BOTH="d4_progress k106_accept_starved k109_stalled_member k110_barrier_history k190_split_live k190_split_stale k190_wave k190_wave_park k204_own_marks_live k204_pin_finish_live k205_forward_cut_live k280_same_size_truncate_live k338_hidden_write k36_recovery k36_segment_recovery k37_segment_rebuild"
ASAN="$BOTH env_removed"
TSAN="$BOTH k005_fence k190_swept_base_live k38_swept_hint_live k423_burst_space member_limit"
cmds() { cat <<'CMDS'
EFS_B6_MODES=slow python3 tests/test_b6_unavailable.py
EFS_B6_MODES=full python3 tests/test_b6_unavailable.py
EFS_B6_MODES=refuse python3 tests/test_b6_unavailable.py
EFS_B6_MODES=down python3 tests/test_b6_unavailable.py
python3 tests/test_cli_surface.py
python3 tests/test_env_removed.py
python3 tests/test_expiry_policy_live.py
python3 tests/test_k005_fenced_mutations.py
python3 tests/test_k106_accept_starved.py handover
K106_EXPECT_VERDICTS=2 python3 tests/test_k106_inflight_live.py reportrewrite
K106_EXPECT_VERDICTS=2 python3 tests/test_k106_inflight_live.py report
K106_EXPECT_VERDICTS=2 python3 tests/test_k106_inflight_live.py commit
python3 tests/test_k110_barrier_history.py
python3 tests/test_k114_false_cut.py flock
python3 tests/test_k114_false_cut.py xattr
python3 tests/test_k114_false_cut.py utimens
python3 tests/test_k114_false_cut.py chmod
python3 tests/test_k114_false_cut.py create
python3 tests/test_k114_false_cut.py append
python3 tests/test_k114_false_cut.py truncate
python3 tests/test_k114_read_sites_live.py mkdir
python3 tests/test_k114_read_sites_live.py query
python3 tests/test_k114_read_sites_live.py getchunks
python3 tests/test_k121_fwd.py
python3 tests/test_k121_late_truncate.py overwrite
python3 tests/test_k121_late_truncate.py session
python3 tests/test_k121_late_truncate.py fenced
python3 tests/test_k121_late_truncate.py slow
python3 tests/test_k122_late_report.py control
python3 tests/test_k122_late_report.py two-delta
python3 tests/test_k122_late_report.py delta
python3 tests/test_k122_late_report.py two
python3 tests/test_k122_late_report.py
python3 tests/test_k126_client_refresh.py rename
python3 tests/test_k126_client_refresh.py unlink
python3 tests/test_k129_dead_appender.py
python3 tests/test_k146_unlock_refused_window.py
python3 tests/test_k188_held_append.py open closed stale-cut lost relen held
python3 tests/test_k188_held_append.py cut
python3 tests/test_k188_held_append.py rewrite
python3 tests/test_k190_dead_set.py commit
python3 tests/test_k190_dead_set.py prepare-pwrite
python3 tests/test_k190_dead_set.py prepare-truncate
python3 tests/test_k190_split.py stale-sets-dead
python3 tests/test_k190_split.py stale-dead
python3 tests/test_k190_split.py stale-live
python3 tests/test_k190_split.py split-dead
python3 tests/test_k190_split.py split-live
python3 tests/test_k190_wave.py skew
python3 tests/test_k190_wave.py lost
python3 tests/test_k190_wave.py proto
python3 tests/test_k190_wave.py park
python3 tests/test_k190_wave.py resolve
python3 tests/test_k190_wave.py decide
python3 tests/test_k190_wave.py prepare
python3 tests/test_k190_wave.py none
python3 tests/test_k22_leader_admission.py
python3 tests/test_k236_cross_mount.py --parked-open
python3 tests/test_k236_cross_mount.py --reopen
python3 tests/test_k236_cross_mount.py --own-barrier
python3 tests/test_k236_cross_mount.py --stat-beside-creates
python3 tests/test_k236_cross_mount.py --created-window-peer
python3 tests/test_k236_cross_mount.py --created-lost-reply --created-first-flush --created-commits
python3 tests/test_k236_cross_mount.py --contended-recall
python3 tests/test_k236_cross_mount.py
python3 tests/test_k236_cross_mount.py --concurrent-shared-writes
python3 tests/test_k236_cross_mount.py --fence-receipt-restart
python3 tests/test_k236_cross_mount.py --cancel-stat --worker-pressure --open-pressure --independent-recall --lost-access-reply --metadata-revision
python3 tests/test_k236_cross_mount.py --recovery --unknown-outcome --idle-requests --fenced-resume --fenced-barrier
python3 tests/test_k236_cross_mount.py --failed-shared-append
python3 tests/test_k236_cross_mount.py --failed-shared-write
python3 tests/test_k236_cross_mount.py --members 6 --fence-receipt
python3 tests/test_k237_again_wait.py
python3 tests/test_k34_stop_put.py
python3 tests/test_k507_damaged_member.py live
python3 tests/test_k507_damaged_member.py
python3 tests/test_k121_dirop.py
python3 tests/test_k329_stat.py lag
python3 tests/test_k329_stat.py busy
python3 tests/test_k329_stat.py signal
python3 tests/test_k329_stat.py silent
cd "$F" && python3 tests/test_k384c_report_race.py
python3 tests/test_k397_fsync_budget.py sixfsync
python3 tests/test_k414_boot_bound.py
python3 tests/test_k414_held_status.py
python3 tests/test_r6_k383_mounted_restart.py --members 4
python3 tests/test_r6_k383_mounted_restart.py --members 6
cd "$F" && python3 tests/test_k249_slot_put_mounted.py --source-id "${EFS_SOURCE_ID:-git-archive}" --work "$(mktemp -u -d "$TMPDIR/efs-K249-XXXXXX")" --out "$(mktemp -u -d "$TMPDIR/k249-out-XXXXXX")"
cd "$F" && python3 tests/test_u1_flush_direct_mounted.py --source-id "${EFS_SOURCE_ID:-git-archive}" --work "$(mktemp -u -d "$TMPDIR/efs-U1-XXXXXX")" --out "$(mktemp -u -d "$TMPDIR/u1-out-XXXXXX")"
CMDS
}
case "${1:-}" in
list) echo "asan $(echo $ASAN | wc -w) tsan $(echo $TSAN | wc -w) test commands $(cmds | wc -l)"; exit 0;;
asan|tsan|tests) ;;
*) echo "usage: $0 asan|tsan|tests|list" >&2; exit 2;;
esac
for v in EFS_STORE_ROOT EFS_MOUNT_ROOT EFS_FUSE_PREFIX TMPDIR; do [ -n "${!v:-}" ] || { echo "$v is not set" >&2; exit 2; }; done
cd "$(dirname "$0")/../../.." || exit 2
export LD_LIBRARY_PATH="$EFS_FUSE_PREFIX/lib64:$EFS_FUSE_PREFIX/lib"
case $1 in
asan) EFS_SAN_ONLY="$ASAN" EFS_SAN_LOGDIR="$TMPDIR/san-asan" exec bash tests/sanitizer_check.sh asan;;
tsan) EFS_SAN_ONLY="$TSAN" EFS_SAN_LOGDIR="$TMPDIR/san-tsan" exec bash tests/sanitizer_check.sh tsan;;
esac
# The list is read back first: in an --eval rule the variable would expand before the Makefile defines it.
bins=$(make -s --eval='mounted-bins: ; @echo $(TEST_SPECIAL_BINS)' mounted-bins)
[ -n "$bins" ] || { echo "no TEST_SPECIAL_BINS" >&2; exit 1; }
make -j16 all $bins > "$TMPDIR/mounted-build.log" 2>&1 || { echo "build failed: $TMPDIR/mounted-build.log" >&2; exit 1; }
out=$(mktemp -d "$TMPDIR/mounted-XXXXXX"); n=0; bad=0
# Entries that need the fault hooks in efs-fuse itself run from a second build of this tree. MOUNTED_ONLY=regex picks.
export F="$out/faults-tree"
mkdir "$F" && cp -a . "$F" && make -C "$F" -s clean && make -C "$F" -j16 fault-gate-bins > "$out/faults-build.log" 2>&1 \
    || { echo "fault build failed: $out/faults-build.log" >&2; exit 1; }
while IFS= read -r cmd; do
    n=$((n + 1))
    timeout 900 bash -c "$cmd" > "$out/$n.log" 2>&1 < /dev/null; rc=$?
    echo "$rc $cmd"
    [ $rc = 0 ] || { bad=$((bad + 1)); grep -E 'FAIL|Error|NOTRUN' "$out/$n.log" | tail -2 | cut -c1-200; }
done < <(cmds | grep -E "${MOUNTED_ONLY:-.}")
echo "ran $n nonzero $bad, logs $out"
[ $bad = 0 ]
