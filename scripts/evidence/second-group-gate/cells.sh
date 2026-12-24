#!/bin/bash
# Second-group gate, mounted cells once on the joint head (node9900).
R=$HOME/orcd/scratch/efs/dce4e254f-second; W=/data1/efs/runs/dce4e254f-second/cells; M=/data1/efs/mounts/dce4e254f-second-cells
grep -q ' /data1 ' /proc/mounts || { echo "no /data1 volume"; echo ALLDONE; exit 1; }
mkdir -p $W/k410 $W/k472 $M/k410 $M/k472 $R/logs/cells || { echo ALLDONE; exit 1; }
for t in head-k410 head-k472; do mkdir $R/$t && tar xzf $R/head.tar.gz -C $R/$t && echo dce4e254f > $R/$t/.commit; done
python3 $R/mutate2.py $R/head-k410/src/server/raft_host.c $W/refuse || { echo "mutate failed"; echo ALLDONE; exit 1; }
for t in head-k410 head-k472; do (cd $R/$t && make -j48 all tests/faults/efsd > $R/logs/cells/build-$t.log 2>&1); r=$?; echo "$(date +%F_%T) host=$(hostname -s) built $t commit=dce4e254f rc=$r make -j48 all tests/faults/efsd cc=$(gcc -dumpfullversion)$([ $t = head-k410 ] && echo ' + mutate2.py on raft_host.c')"; done
(cd $R/head-k410 && EFS_STORE_ROOT=$W/k410 TMPDIR=$M/k410 K410_FLAG=$W/refuse timeout 900 python3 $R/mounted2.py > $R/logs/cells/k410.log 2>&1); echo "k410 rc=$? $(date +%T)"; grep -E "^[A-F] |^plain|^after|Error" $R/logs/cells/k410.log
(cd $R/head-k472 && EFS_STORE_ROOT=$W/k472 EFS_MOUNT_ROOT=$M/k472 TMPDIR=$M/k472 timeout 900 python3 tests/k472_mounted_signal_eintr.py > $R/logs/cells/k472.log 2>&1); echo "k472 rc=$? $(date +%T)"; tail -25 $R/logs/cells/k472.log | cut -c1-220
echo ALLDONE
