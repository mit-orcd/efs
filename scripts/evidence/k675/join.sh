#!/bin/bash
run=k675j-ca56; R=/data1/04/$run
findmnt -T /data1/04 -n -o TARGET | grep -q /data1 || { echo NOTRUN slot; exit 1; }
[ -e $R ] && { echo NOTRUN $R used; exit 1; }
mkdir -p $R/T $R/l $R/s $R/tmp /tmp/efs/mounts/$run || exit 1
ss -ltn | grep -qE ':188[0-9][0-9]\s' && { echo NOTRUN ports busy; exit 1; }
git -C $HOME/orcd/scratch/efs/efs-src.git archive src/cd8eda2680c0-tree | tar -x -C $R/T || { echo NOTRUN tree; exit 1; }
cd $R/T
export EFS_STORE_ROOT=$R/s TMPDIR=$R/tmp EFS_MOUNT_ROOT=/tmp/efs/mounts EFS_TRANSPORT=tcp EFS_TEST_NORMAL_UNMOUNT=1 EFS_EVIDENCE_PORTS=18800-18899 PYTHONDONTWRITEBYTECODE=1
export EFS_FUSE_PREFIX=$HOME/efs/libfuse/3.18.3 LD_LIBRARY_PATH=$HOME/efs/libfuse/3.18.3/lib
cell() { local n=$1; shift; timeout 3000 bash -c "$*" > $R/l/$n.log 2>&1 </dev/null; echo "CELL $n rc=$?"; }
cell build "make -j8 test-bins"
cell k675poll "python3 tests/test_k675_poll.py"
cell k664unit "./tests/test_k664_import_stamp && python3 tests/test_k664_reply_stamp.py"
cell makei "make -i test"
echo "makei ignored: $(grep -c '(ignored)' $R/l/makei.log)"; grep '(ignored)' $R/l/makei.log | cut -c1-200
cell k675cell "python3 tests/test_k675_fence_wake.py"; tail -5 $R/l/k675cell.log | cut -c1-200
for p in commit report reportrewrite; do cell k106-$p "K106_EXPECT_VERDICTS=2 python3 tests/test_k106_inflight_live.py $p"; tail -2 $R/l/k106-$p.log | cut -c1-200; done
cell k109 "python3 tests/test_k109_stalled_member_unmount.py"; tail -2 $R/l/k109.log | cut -c1-200
cell k106accept "python3 tests/test_k106_accept_starved.py handover"; tail -2 $R/l/k106accept.log | cut -c1-200
want="identified_resolve inode_lock_stripes k005_fence k122_report_loop k150_collector k170_open_flush k171_append_handoff k171_append_identity k171_fixture_barrier k171_progress k171_report_wait k171_setattr_wait k171_ticket_wait k190_cut k206_namespace_size k224_table_race k226_record_lock_release k263_read_pair k264_rdcache k383_recovery_forward k387_oneshot k401_prefetch k401_stale_image k410_setattr_busy k465_read_cap k470_open_real k473_read_path k510_open_trunc k510_stale_resize k510_truncate_caller k518_lock_window k664_import_stamp k675_poll put_ticket_batch readdir_large report_resolve session_latch stale_pull_order statfs_refresh_order"
for m in asan tsan; do
  only=""; list=$(sed -n "/^default_list_$m()/,/^LEOF$/p" tests/sanitizer_check.sh | cut -d'|' -f1)
  for w in $want; do grep -qx "$w" <<<"$list" && only="$only $w"; done
  echo "$m entries:$(wc -w <<<"$only")"
  cell $m "EFS_SAN_RUN_JOBS=2 EFS_SAN_ONLY='$only' EFS_SAN_LOGDIR=$R/l/$m.d bash tests/sanitizer_check.sh $m"
  grep -E "^(FAIL|NOTRUN|TIMEOUT)|VERDICT|verdict|^(PASS|FAIL) *:|[0-9]+ pass" $R/l/$m.log | tail -8 | cut -c1-200
done
echo mounts $(grep -c $run /proc/mounts) procs $(pgrep -u $USER -f "$R/" | wc -l)
echo ALL DONE
