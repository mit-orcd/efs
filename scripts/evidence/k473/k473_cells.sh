#!/bin/bash
# K473 mounted cell on one client, two mounts of one cluster; base and fix arms in turn, per round.
# k473_cells.sh SEED SECS ROUNDS OUTDIR BASE_FUSE FIX_FUSE LOAD     (inside a screen; OUTDIR/arms.jsonl, *.log)
set -uo pipefail
SEED=$1 SECS=$2 ROUNDS=$3 OUT=$4 BASE=$5 FIX=$6 L=$7
R=/tmp/efs/mounts/$(basename "$OUT")
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=${EFS_RDMA_DEV:-mlx5_2}
mkdir -p $R/a $R/b $OUT
for r in $(seq $ROUNDS); do
    for arm in base fix; do
        bin=$BASE; [ $arm = fix ] && bin=$FIX
        $bin $SEED $R/a -f >> $OUT/$arm-a.log 2>&1 < /dev/null & PA=$!
        $bin $SEED $R/b -f >> $OUT/$arm-b.log 2>&1 < /dev/null & PB=$!
        for _ in $(seq 300); do mountpoint -q $R/a && mountpoint -q $R/b && break; sleep 0.1; done
        mountpoint -q $R/a && mountpoint -q $R/b || { echo MOUNT_FAILED; exit 1; }
        f=$R/a/$arm-$r
        head -c 1048576 /dev/urandom > $f && sync $f || { echo CREATE_FAILED; exit 1; }
        cell() { echo "{\"round\":$r,\"arm\":\"$arm\",\"cell\":\"$1\",\"result\":$2}" | tee -a $OUT/arms.jsonl; }
        cell same    "$($L $SECS $f $f)"
        cell other   "$($L $SECS $R/b/$arm-$r $f)"
        cell mib     "$(K473_BYTES=1048576 $L $SECS $f $f)"
        cell eof     "$($L $SECS eof trunc0 $f.eof $R/b/$arm-$r.eof)"
        rm -f $f $f.eof
        fusermount3 -u $R/a; fusermount3 -u $R/b; wait $PA $PB 2>/dev/null
    done
done
for f in $OUT/*.log; do echo "$(basename $f) slow=$(grep -c 'efs: read slow' $f) max_rounds=$(sed -n 's/.*efs: read rounds .* rounds=\([0-9]*\).*/\1/p' $f | sort -n | tail -1)"; done
echo RUN_DONE
