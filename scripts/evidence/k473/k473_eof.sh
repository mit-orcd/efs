#!/bin/bash
# K473 end-of-file cell: each TREE (name:efs-fuse:seed, its own cluster) in turn, per round and per mode.
# k473_eof.sh SECS ROUNDS OUTDIR LOAD TREE...        (inside a screen; OUTDIR/arms.jsonl, one log set per arm)
set -uo pipefail
SECS=$1 ROUNDS=$2 OUT=$3 L=$4; shift 4
R=/tmp/efs/mounts/$(basename "$OUT")
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=${EFS_RDMA_DEV:-mlx5_2}
mkdir -p $R/a $R/b $OUT
for r in $(seq $ROUNDS); do
    for mode in trunc0 trunchalf newfile lag0; do
        for t; do
            IFS=: read -r name fuse ip port <<<"$t"
            arm=$name-$mode-$r
            $fuse $ip:$port $R/a -f > $OUT/$arm-a.log 2>&1 < /dev/null & PA=$!
            $fuse $ip:$port $R/b -f > $OUT/$arm-b.log 2>&1 < /dev/null & PB=$!
            for _ in $(seq 300); do mountpoint -q $R/a && mountpoint -q $R/b && break; sleep 0.1; done
            mountpoint -q $R/a && mountpoint -q $R/b || { echo MOUNT_FAILED $arm; exit 1; }
            res=$($L $SECS eof $mode $R/a/$arm $R/b/$arm 2> $OUT/$arm-load.log)
            holes=$(sed -n 's/.*efs: read hole .* holes=\([0-9]*\).*/\1/p' $OUT/$arm-a.log | tail -1)
            eio=$(cat $OUT/$arm-a.log $OUT/$arm-b.log | grep -c reply-eio)
            echo "{\"arm\":\"$arm\",\"tree\":\"$name\",\"mode\":\"$mode\",\"round\":$r,\"holes_a\":${holes:-0},\"reply_eio\":$eio,\"result\":${res:-null}}" | tee -a $OUT/arms.jsonl
            rm -f $R/a/$arm
            fusermount3 -u $R/a; fusermount3 -u $R/b; wait $PA $PB 2>/dev/null
        done
    done
done
echo RUN_DONE
