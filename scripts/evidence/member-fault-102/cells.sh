# Named member-fault tests on one mount host. usage: cells.sh REF RUN ADDR
REF=$1; RUN=$2; ADDR=$3
# everything this run writes is on /data1: the scratch quota filled four times on Dec 28
D=/data1/14/$RUN
mkdir "$D" "$D/src" "$D/log" "$D/store" "$D/tmp" || { echo "RESULT run directory exists or not writable"; exit 1; }
git -C $HOME/orcd/scratch/efs/efs-src.git archive $REF Makefile include src tests scripts deps | tar -x -C $D/src || exit 1
cd $D/src
{ timeout 900 make libfuse && timeout 900 make -j8 && timeout 900 make tests/faults/efsd tests/faults/fullwait-client tests/faults/symlink-replay-client; } > $D/build.log 2>&1
rc=$?; echo "RESULT build rc=$rc"; [ $rc = 0 ] || exit 1
export EFS_STORE_ROOT=$D/store TMPDIR=$D/tmp EFS_MOUNT_ROOT=/tmp/efs/mounts/$RUN EFS_EVIDENCE_PORTS=23400-23700 MEMBER_PROOF=1
mkdir -p $EFS_MOUNT_ROOT
one() { n=$1; shift; timeout 900 env "$@" > $D/log/$n.log 2>&1; echo "RESULT $n rc=$? $(date +%H:%M:%S)"; }
H=scripts/evidence/member-fault-102/held_put.py
# units: no transport
for t in k106_commit_cut k106_poke_wait k545_reads_refused k545_halted_member k545_attach_fail_reader k545_image_refused k594_send_copy; do one unit-$t python3 tests/test_$t.py; done
for tr in tcp rdma; do
  e="EFS_TRANSPORT=$tr K106_TRANSPORT=$tr"
  [ $tr = rdma ] && e="$e EFS_RDMA_DEV=mlx5_2"
  t=""; [ $tr = rdma ] && t="EFS_TEST_HOST=$ADDR"
  one $tr-k106_halt_fsync $e python3 tests/test_k106_halt_fsync_live.py
  one $tr-k106_halt_meta $e K106_META=1 python3 tests/test_k106_halt_fsync_live.py
  one $tr-k106_halt_trunc $e K106_TRUNC=1 python3 tests/test_k106_halt_fsync_live.py
  one $tr-k106_accept_starved $e python3 tests/test_k106_accept_starved.py handover
  one $tr-k106_accept_prlimit $e python3 tests/test_k106_accept_starved.py prlimit
  for a in 1 2 3; do one $tr-k106_flock_$a $e python3 tests/test_k106_flock_guards.py $a; done
  one $tr-k109 $e python3 tests/test_k109_stalled_member_unmount.py
  one $tr-k135 $e python3 tests/test_k135_refused_full_put.py
  one $tr-k90 $e python3 tests/test_k90_unmount_enospc.py
  one $tr-k545_wal_image $e python3 tests/test_k545_wal_failed_image.py
  one $tr-held_stop $e $t python3 $H stop
  one $tr-held_kill $e $t python3 $H kill
done
one tcp-k106_inflight python3 tests/test_k106_inflight_live.py
echo "RESULT done"
