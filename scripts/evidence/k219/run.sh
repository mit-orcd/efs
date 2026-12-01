#!/bin/sh
# run.sh RUNDIR TREE SHAPE RUNS FIRST [control]: forced.py in the tree build.sh made, over loopback TCP in a private
# network and mount namespace (no IB devices), ports 19200 to 19299. Output: RUNDIR/out/TREE-SHAPE[-control].log.
R=$1; t=$2; shape=$3; . $R/env
mkdir -p $R/$t/scripts/evidence/k219 && cp $R/in/forced.py $R/$t/scripts/evidence/k219/ && cd $R/$t || exit 1
log=$R/out/$t-$shape${6:+-$6}.log
EFS_EVIDENCE_PORTS=19200-19299 EFS_EVIDENCE_REUSE=1 unshare -rnm sh -c \
  'ip link set lo up && mount -t tmpfs none /dev/infiniband && exec "$@"' sh \
  timeout -k 30 1800 python3 scripts/evidence/k185/gate_ports.py scripts/evidence/k219/forced.py $shape $4 $5 $6 >> $log 2>&1
rc=$?
echo "$t $shape $6 runs $4 from $5: rc=$rc"
