#!/bin/bash
# K473: several files at once on one mount, a writer and a reader each, on the bucket trace build
# (bucket_trace.py). k473_many.sh SEED SECS FILES OUTDIR TRACE_FUSE LOAD   (inside a screen)
set -uo pipefail
SEED=$1 SECS=$2 N=$3 OUT=$4 FUSE=$5 L=$6
R=/tmp/efs/mounts/$(basename "$OUT")
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=${EFS_RDMA_DEV:-mlx5_2}
mkdir -p $R/a $OUT
$FUSE $SEED $R/a -f > $OUT/fuse.log 2>&1 < /dev/null & P=$!
for _ in $(seq 300); do mountpoint -q $R/a && break; sleep 0.1; done
mountpoint -q $R/a || { echo MOUNT_FAILED; exit 1; }
for i in $(seq $N); do head -c 1048576 /dev/urandom > $R/a/many-$i || exit 1; done
sync $R/a/many-*
for i in $(seq $N); do
    b=131072; [ $((i % 2)) = 0 ] && b=1048576
    K473_BYTES=$b $L $SECS $R/a/many-$i $R/a/many-$i > $OUT/load-$i-$b.json & w[$i]=$!
done
wait ${w[@]}
rm -f $R/a/many-*
fusermount3 -u $R/a; wait $P
for f in $OUT/load-*.json; do echo "$(basename $f .json) $(cat $f)"; done
grep 'efs: trace bucket' $OUT/fuse.log | tail -1
grep -E 'efs: read (rounds|slow)' $OUT/fuse.log | tail -5
echo RUN_DONE
