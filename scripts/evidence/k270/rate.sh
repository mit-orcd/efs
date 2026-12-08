#!/bin/bash
# Healthy and degraded read rate: three healthy reads, then member 3 stopped
# and six degraded ones (c, then a1 again), five alternated clusters a side.
# Same directory and variables as series.sh.
set -u
cd "$(dirname "$0")/../../.."
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=${EFS_RDMA_DEV:-mlx5_0} EFS_STORE_ROOT=/data1/efs/runs/${RUN:?}
export TMPDIR=/tmp/$RUN-w EFS_EVIDENCE_PORTS=${PORTS:-48000-48999} EFS_EVIDENCE_REUSE=1
for t in stock-base stock-head; do [ -f $t/tests/store_root.py ] || { echo "$t has no tests/store_root.py: stores would not go to the data volume" >&2; exit 2; }; done
for i in 1 2 3 4 5; do
    if [ $((i % 2)) = 1 ]; then order="base head"; else order="head base"; fi
    for s in $order; do
        echo "== stock-$s-$i"; uptime
        timeout 900 python3 scripts/evidence/k270/run.py stock-$s "$TMPDIR/r-$s-$i" a1,a1,a1,c,a1,a1,a1,a1,a1,verify
        echo "rc=$?"
        if [ -d "$TMPDIR/r-$s-$i" ]; then rm -rf -- "$TMPDIR/r-$s-$i"; fi
        find "$EFS_STORE_ROOT" -mindepth 1 -maxdepth 1 -name 'c-*' -exec rm -rf -- {} +
    done
done
echo SERIES-DONE
