#!/bin/sh
# others.sh RUNDIR [KINDS] [RUNS] [control]: others.py in the tree RUNDIR/others (build.sh RUNDIR others), one kind after the other,
# over loopback TCP in a private network and mount namespace (no IB devices), ports 19200 to 19299. Results in
# RUNDIR/out/others-KIND.log, one line a kind and DONE in RUNDIR/out/series.txt. Start it in a screen.
R=$1; . $R/env
mkdir -p $R/others/scripts/evidence/k219 && cp $R/in/others.py $R/others/scripts/evidence/k219/ && cd $R/others || exit 1
for k in ${2:-truncate unlink reserve reserve-unaligned reserve-early batch}; do
  s=$(date +%s)
  EFS_EVIDENCE_PORTS=19200-19299 EFS_EVIDENCE_REUSE=1 unshare -rnm sh -c \
    'ip link set lo up && mount -t tmpfs none /dev/infiniband && exec "$@"' sh \
    timeout -k 30 1800 python3 scripts/evidence/k185/gate_ports.py scripts/evidence/k219/others.py $k ${3:-10} 1 $4 \
    >> $R/out/others-$k${4:+-$4}.log 2>&1
  echo "$k $4 rc=$? $(($(date +%s)-s))s" >> $R/out/series.txt
done
echo DONE >> $R/out/series.txt
