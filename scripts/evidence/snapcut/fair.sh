#!/bin/bash
# usage: fair.sh BYTES   After extra.sh: the one-member-killed cell with the group 2 leader as the victim, ten runs per
# sha, alternating, control first in every second pair. Same trees and store directory as cells.sh BYTES.
set -u
N=${1:?usage: fair.sh BYTES}; HERE=$(cd "$(dirname "$0")" && pwd); TAG=cut$N-2134454c; R=$HOME/orcd/scratch/efs; S=/data1/10/$TAG
while screen -ls | grep -q "[.]cutx-2134454c[[:space:]]"; do sleep 20; done
export EFS_FUSE_PREFIX=$HOME/efs/libfuse/3.18.3 EFS_MOUNT_ROOT=/tmp/efs/mounts/$TAG
for c in a91858deaf7f d051859e2379; do python3 $HERE/make_cells.py $R/$c-$TAG $N || exit 1; done
for p in $(seq 10); do
  arms="head ctl"; [ $((p % 2)) = 0 ] && arms="ctl head"
  for a in $arms; do
    c=a91858deaf7f; [ $a = ctl ] && c=d051859e2379
    D=$S/l$p-$a-leader2; [ -e $D ] && { echo "$D exists"; exit 1; }
    mkdir -p $D; cd $R/$c-$TAG || exit 1; s=$(date +%s)
    [ $(pgrep -c -x efsd) = 0 ] || { echo "efsd running"; exit 1; }
    EFS_STORE_ROOT=$D TMPDIR=$D K106_KEEP=1 K106_META=1 K106_QUOTA=16G timeout 600 python3 tests/cell_cut_leader2.py > $D/out.log 2>&1
    rc=$?; logs=$(find $D -type f -name 'n[0-9].log' | sort)
    cuts=; for f in $logs; do cuts="$cuts $(basename $f .log)=$(grep -c 'raft-snap: start group=' $f)"; done
    echo "== pair $p $a rc=$rc secs=$(($(date +%s)-s)) cuts:$cuts wal_sync_failed=$(cat $logs | grep -c 'kv wal sync failed') advance_over_20ms=$(cat $logs | grep -c 'raft-snap: advance') error_lines=$(grep -c '^  error' $D/out.log)"
    grep "^K106 halt\|KILL\|Error" $D/out.log | cut -c1-200
    python3 $HERE/slow.py $D | grep "^RUN\|dur=\|ENDED\|last cut" | cut -c1-240
  done
done
echo ALLDONE
