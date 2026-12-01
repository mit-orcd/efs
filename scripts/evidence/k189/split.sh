#!/bin/sh
# split.sh RUNDIR TREE RUNS CASE...: split.py's cases in the tree RUNDIR/TREE that scripts/evidence/k219/build.sh made,
# over loopback TCP in a private network and mount namespace (no IB devices), ports 19200 to 19299. Results in
# RUNDIR/out/TREE-CASE.log, one line a case and DONE in RUNDIR/out/series-TREE.txt. Start it in a screen.
R=$1; t=$2; n=$3; shift 3; . $R/env
mkdir -p $R/$t/scripts/evidence/k189 && cp $R/in/split.py $R/$t/scripts/evidence/k189/ && cd $R/$t || exit 1
for k in "$@"; do
  s=$(date +%s)
  EFS_EVIDENCE_PORTS=19200-19299 EFS_EVIDENCE_REUSE=1 unshare -rnm sh -c \
    'ip link set lo up && mount -t tmpfs none /dev/infiniband && exec "$@"' sh \
    timeout -k 30 1800 python3 scripts/evidence/k185/gate_ports.py scripts/evidence/k189/split.py $k $n 1 \
    >> $R/out/$t-$k.log 2>&1
  echo "$t $k rc=$? $(($(date +%s)-s))s" >> $R/out/series-$t.txt
done
echo "DONE $t" >> $R/out/series-$t.txt
