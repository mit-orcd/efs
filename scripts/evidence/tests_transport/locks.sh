#!/bin/bash
# usage (on a held fcstor mount host with an mlx5 card, in a screen): locks.sh RUN /data1/NN TREE_REF
# The 13 lock cells with EFS_TRANSPORT unset and rdma, then test_k21 forced back to TCP, which must fail.
# Private loopback clusters. RESULT lines and every test's log go to /tmp/efs/logs/RUN.
R=${1:?run}; S=/tmp/efs/runs/$R/src; D=${2:?store volume}/$R; REF=${3:?tree ref}; O=/tmp/efs/logs/$R
mkdir -p $S $D/t $O /tmp/efs/mounts/$R
exec > $O/run.log 2>&1
set -x
git -C ~/orcd/scratch/efs/efs-src.git archive $REF Makefile include src tests scripts deps | tar -x -C $S || exit 1
cd $S && make libfuse && make -j8 efsd efs-mgmt efs-fuse libefs.a tests/faults/efsd tests/faults/flock-client tests/faults/fullwait-client > $O/make.log 2>&1 || { echo BUILD FAILED; exit 1; }
set +x
export EFS_STORE_ROOT=$D TMPDIR=$D/t EFS_MOUNT_ROOT=/tmp/efs/mounts/$R MEMBER_PROOF=1
CELLS='k114_false_cut:flock k120_flock_resend:parked k120_flock_resend:granted k120_flock_resend:leader k142_ordered_wait:
k146_flock_release_retry: k146_unlock_refused_window: k21_flock_admission: k226_lock_release_mounted:
k226_waiter_owed_mounted: k227_partial_unlock_mounted: k228_setlkw_open: k235_ofd_release_mounted:'
run() { # log-name transport script args...
  local n=$1 tr=$2 s=$3; shift 3; local t0=$SECONDS
  if [ $tr = unset ]; then env -u EFS_TRANSPORT -u EFS_RDMA_DEV timeout -k 30 900 python3 $s "$@" </dev/null > $O/$n.log 2>&1
  else env EFS_TRANSPORT=$tr EFS_RDMA_DEV=mlx5_2 timeout -k 30 900 python3 $s "$@" </dev/null > $O/$n.log 2>&1; fi
  echo "RESULT $n rc=$? secs=$((SECONDS-t0)) load=$(cut -d' ' -f1 /proc/loadavg)"
}
for tr in unset rdma; do for c in $CELLS; do n=${c%%:*}; a=${c#*:}; run $n-$a-$tr $tr tests/test_$n.py $a; done; done
sed "s/env\['EFS_TRANSPORT'\] = k.run_transport(env)/env['EFS_TRANSPORT'] = 'tcp'/" tests/test_k21_flock_admission.py > tests/break_k21.py
grep -n "EFS_TRANSPORT'\] = " tests/break_k21.py
run break-k21-forced-tcp rdma tests/break_k21.py
echo DONE
