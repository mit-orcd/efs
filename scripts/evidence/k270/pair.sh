#!/bin/bash
# Paired rate: one cluster, reading mounts alternating base (A) and head (B).
# Same directory and variables as series.sh.
set -u
cd "$(dirname "$0")/../../.."
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=${EFS_RDMA_DEV:-mlx5_0} EFS_STORE_ROOT=/data1/efs/runs/${RUN:?}
export TMPDIR=/tmp/$RUN-w EFS_EVIDENCE_PORTS=${PORTS:-48000-48999} EFS_EVIDENCE_REUSE=1
for t in stock-base stock-head; do [ -f $t/tests/store_root.py ] || { echo "$t has no tests/store_root.py: stores would not go to the data volume" >&2; exit 2; }; done
export K270_FUSE_B=$PWD/stock-head/efs-fuse
H=a1,a1,a1,a1,a1,a1,a1,a1,a1,a1
E=a8,a8,a8,a8,a8,a8
for i in 1 2 3; do
    echo "== pair-$i"; uptime
    timeout 900 python3 scripts/evidence/k270/run.py stock-base "$TMPDIR/p-$i" $H,$H,$E,c,$H,$H,verify,verify
    echo "rc=$?"
    if [ -d "$TMPDIR/p-$i" ]; then rm -rf -- "$TMPDIR/p-$i"; fi
    find "$EFS_STORE_ROOT" -mindepth 1 -maxdepth 1 -name 'c-*' -exec rm -rf -- {} +
done
echo SERIES-DONE
