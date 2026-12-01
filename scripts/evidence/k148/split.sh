#!/bin/sh
# split.sh RUNDIR TREE [RUNS]: split.py (brief, stop, then kill) in the tree RUNDIR/TREE that scripts/evidence/k219/build.sh
# made, over loopback TCP in a private network and mount namespace (no IB devices), ports 19200 to 19299. Results in
# RUNDIR/out/TREE-CASE.log, one line a case and DONE in RUNDIR/out/series.txt. Start it in a screen.
R=$1; t=$2; . $R/env
mkdir -p $R/$t/scripts/evidence/k148 && cp $R/in/split.py $R/$t/scripts/evidence/k148/ && cd $R/$t || exit 1
for k in brief stop kill; do
  s=$(date +%s)
  EFS_EVIDENCE_PORTS=19200-19299 EFS_EVIDENCE_REUSE=1 unshare -rnm sh -c \
    'ip link set lo up && mount -t tmpfs none /dev/infiniband && exec "$@"' sh \
    timeout -k 30 1800 python3 scripts/evidence/k185/gate_ports.py scripts/evidence/k148/split.py $k ${3:-10} 1 \
    >> $R/out/$t-$k.log 2>&1
  echo "$t $k rc=$? $(($(date +%s)-s))s" >> $R/out/series.txt
done
echo "DONE $t" >> $R/out/series.txt
