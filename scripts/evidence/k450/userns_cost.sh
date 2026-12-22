#!/bin/bash
# Client half of userns_cost.py. Args: BINDIR (head/ and base/ efs-fuse) SEED MNTBASE OUTDIR. Needs a running
# cluster whose metadata leader is on another host, strace, and ptrace_scope 0.
BIN=$1 SEED=$2 M=$3 OUT=$4 HERE=$(cd "$(dirname "$0")" && pwd)
mkdir -p $M/head $M/base $OUT
for a in head base; do
    $BIN/$a/efs-fuse $SEED $M/$a -f -ofsname=none,subtype=efs-fuse > $OUT/fuse-$a.log 2>&1 &
    echo $! > $OUT/fuse-$a.pid
    for i in $(seq 100); do mountpoint -q $M/$a && break; sleep 0.3; done
    mountpoint -q $M/$a || { echo mount $a failed; exit 1; }
done
NS="unshare -U -r python3 $HERE/userns_cost.py $M/head $M/base"
$NS setup && $NS time
for arm in A B C D; do
    mnt=head; [ $arm = C ] && mnt=base
    for op in open stat; do
        strace -f -qq -e trace=openat -o $OUT/$arm-$op.strace -p $(cat $OUT/fuse-$mnt.pid) & S=$!
        sleep 1; $NS count $arm $op; sleep 1; kill -INT $S; wait $S
        echo "$arm $op /proc opens per 100 calls: status=$(grep -c '/proc/[0-9]*/status' $OUT/$arm-$op.strace) uid_map=$(grep -c 'uid_map' $OUT/$arm-$op.strace) gid_map=$(grep -c 'gid_map' $OUT/$arm-$op.strace)"
    done
done
gcc -O2 $HERE/readcost.c -o $OUT/readcost && { unshare -U -r sleep 60 & P=$!; sleep 1; $OUT/readcost $P; kill $P; }
for a in head base; do fusermount3 -u $M/$a; done
wait
echo DONE
