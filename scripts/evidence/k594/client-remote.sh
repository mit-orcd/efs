#!/bin/bash
# The mount host's side of members.sh. client-remote.sh CTL TREES SLOT "A1,A2,A3" "RUN:PORTBASE ..." (A = address)
ctl=$1 trees=$2 slot=$3 addrs=$4 runs=$5
for spec in $runs; do
  run=${spec%:*} base=${spec#*:} d=$ctl/${spec%:*} R=$slot/$(basename $ctl)-${spec%:*}
  mkdir -p $d $R/tmp /tmp/efs/mounts || exit 1
  IFS=, read -r a1 a2 a3 <<< "$addrs"
  touch $d/n1.log $d/n2.log $d/n3.log   # the cell links to them before the members may have written
  (cd $trees-${run%-*} && K594_CTL=$d K594_MEMBERS=$a1:$((base+1)),$a2:$((base+2)),$a3:$((base+3)) \
    EFS_TRANSPORT=${run#*-} EFS_RDMA_DEV=mlx5_2 EFS_STORE_ROOT=$R TMPDIR=$R/tmp EFS_MOUNT_ROOT=/tmp/efs/mounts \
    timeout 900 /usr/bin/python3 scripts/evidence/k594/mounted_cell.py $a1 > $d/cell.log 2>&1)
  echo "RUN $run rc=$?"; grep -E '^(CELL|MOUNT|MEMBER|RESULT)' $d/cell.log | cut -c1-240
  touch $d/quit
done
echo DONE
