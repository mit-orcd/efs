#!/bin/bash
# usage: more.sh BYTES   Tops the killed-leader series up to ten valid runs per sha: member 3 (which K106 makes the
# leader of groups 0 and 2) SIGKILLed, 3 more runs on the head and 5 more on the control. Same trees and env as fair.sh.
set -u
N=${1:?usage: more.sh BYTES}; HERE=$(cd "$(dirname "$0")" && pwd); TAG=cut$N-2134454c; R=$HOME/orcd/scratch/efs; S=/data1/10/$TAG
export EFS_FUSE_PREFIX=$HOME/efs/libfuse/3.18.3 EFS_MOUNT_ROOT=/tmp/efs/mounts/$TAG
i=0
for a in head ctl ctl head head ctl ctl ctl; do
  i=$((i+1)); c=a91858deaf7f; [ $a = ctl ] && c=d051859e2379
  D=$S/m$i-$a-killed3; [ -e $D ] && { echo "$D exists"; exit 1; }
  mkdir -p $D; cd $R/$c-$TAG || exit 1
  [ $(pgrep -c -x efsd) = 0 ] || { echo "efsd running"; exit 1; }
  EFS_STORE_ROOT=$D TMPDIR=$D K106_KEEP=1 K106_META=1 K106_QUOTA=16G timeout 600 python3 tests/cell_cut_killed.py > $D/out.log 2>&1
  rc=$?; logs=$(find $D -type f -name 'n[0-9].log' | sort)
  echo "== run $i $a rc=$rc wal_sync_failed=$(cat $logs | grep -c 'kv wal sync failed') advance_over_20ms=$(cat $logs | grep -c 'raft-snap: advance') error_lines=$(grep -c '^  error' $D/out.log) terms: $(grep -ah 'leader steps down term=' $logs | grep -o 'group=[0-9]* leader steps down term=[0-9]*' | awk '{print $1":"$NF}' | tr '\n' ' ')"
  grep "^K106 halt\|member killed\|Error" $D/out.log | cut -c1-200
  python3 $HERE/slow.py $D | grep "dur=\|last txn\|last cut" | cut -c1-240
done
echo ALLDONE
