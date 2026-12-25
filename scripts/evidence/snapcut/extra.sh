#!/bin/bash
# usage: extra.sh BYTES   After cells.sh: the stalled cell five more times per sha, alternating, control first in every
# second pair. Same trees and store directory as cells.sh BYTES; waits for its screen to end.
set -u
N=${1:?usage: extra.sh BYTES}; TAG=cut$N-2134454c; R=$HOME/orcd/scratch/efs; S=/data1/10/$TAG
while screen -ls | grep -q "[.]$TAG[[:space:]]"; do sleep 20; done
export EFS_FUSE_PREFIX=$HOME/efs/libfuse/3.18.3 EFS_MOUNT_ROOT=/tmp/efs/mounts/$TAG
for p in 1 2 3 4 5; do
  arms="head ctl"; [ $((p % 2)) = 0 ] && arms="ctl head"
  for a in $arms; do
    c=a91858deaf7f; [ $a = ctl ] && c=d051859e2379
    D=$S/x$p-$a-stalled; [ -e $D ] && { echo "$D exists"; exit 1; }
    mkdir -p $D; cd $R/$c-$TAG || exit 1; s=$(date +%s)
    [ $(pgrep -c -x efsd) = 0 ] || { echo "efsd running"; exit 1; }
    EFS_STORE_ROOT=$D TMPDIR=$D K106_KEEP=1 K106_META=1 K106_QUOTA=16G timeout 600 python3 tests/cell_cut.py > $D/out.log 2>&1
    rc=$?; logs=$(find $D -type f -name 'n[0-9].log' | sort)
    cuts=; for f in $logs; do cuts="$cuts $(basename $f .log)=$(grep -c 'raft-snap: start group=' $f)"; done
    echo "== pair $p $a rc=$rc secs=$(($(date +%s)-s)) cuts:$cuts elections=$(cat $logs | grep -c ' became leader term=') wal_sync_failed=$(cat $logs | grep -c 'kv wal sync failed') installs=$(cat $logs | grep -c 'import installed') advance_over_20ms=$(cat $logs | grep -c 'raft-snap: advance') error_lines=$(grep -c '^  error' $D/out.log)"
    grep "^K106" $D/out.log | cut -c1-120
  done
done
echo ALLDONE
