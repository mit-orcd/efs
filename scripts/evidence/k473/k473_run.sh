#!/bin/bash
# K473 client: two mounts of one cluster on fcstor005; cells: writer A + reader A ("same"), writer A + reader B ("second").
# k473_run.sh SEED SECS ROUNDS OUTFILE
set -uo pipefail
SEED=$1; SECS=$2; ROUNDS=$3; OUT=$4
T=${T:-$HOME/orcd/scratch/efs/3fbbc86b8-k473}
L=$HOME/orcd/scratch/efs/k473-load
R=/tmp/efs/mounts/k473-$USER
MA=$R/a; MB=$R/b
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2
mkdir -p $MA $MB
: > $OUT
"$T/efs-fuse" $SEED $MA -f > $R/a.log 2>&1 < /dev/null & PA=$!
"$T/efs-fuse" $SEED $MB -f > $R/b.log 2>&1 < /dev/null & PB=$!
for _ in $(seq 300); do mountpoint -q $MA && mountpoint -q $MB && break; sleep 0.1; done
mountpoint -q $MA && mountpoint -q $MB || { echo "MOUNT_FAILED" >> $OUT; exit 1; }
head -c 1048576 /dev/urandom > $MA/f || { echo "CREATE_FAILED" >> $OUT; exit 1; }
sleep 2
for r in $(seq $ROUNDS); do
    echo "{\"round\":$r,\"cell\":\"same\",\"result\":$($L $SECS $MA/f $MA/f)}" >> $OUT
    echo "{\"round\":$r,\"cell\":\"second\",\"result\":$($L $SECS $MA/f $MB/f)}" >> $OUT
done
fusermount3 -u $MA; fusermount3 -u $MB
wait $PA $PB 2>/dev/null
echo RUN_DONE >> $OUT
