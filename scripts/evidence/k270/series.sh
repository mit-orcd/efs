#!/bin/bash
# K270 option 1, base against head on one RDMA host. In a directory holding
# scripts/evidence/k270/ and built trees {stock,probe}-{base,head}:
#   RUN=k270 PORTS=48000-48999 bash scripts/evidence/k270/series.sh > series.log 2>&1
# Stores: /data1/efs/runs/$RUN (must exist). Work and mounts: /tmp/$RUN-w.
set -u
cd "$(dirname "$0")/../../.."
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=${EFS_RDMA_DEV:-mlx5_0} EFS_STORE_ROOT=/data1/efs/runs/${RUN:?}
export TMPDIR=/tmp/$RUN-w EFS_EVIDENCE_PORTS=${PORTS:-48000-48999} EFS_EVIDENCE_REUSE=1
for t in {stock,probe}-{base,head}; do [ -f $t/tests/store_root.py ] || { echo "$t has no tests/store_root.py: stores would not go to the data volume" >&2; exit 2; }; done
one() { # name tree cases
    echo "== $1 tree=$2 cases=$3"; uptime
    timeout 900 python3 scripts/evidence/k270/run.py $2 "$TMPDIR/$1" $3
    echo "rc=$?"
    if [ -d "$TMPDIR/$1" ]; then rm -rf -- "$TMPDIR/$1"; fi
    find "$EFS_STORE_ROOT" -mindepth 1 -maxdepth 1 -name 'c-*' -exec rm -rf -- {} +
}
CASES=a1,a1,a1,a8,a8,d4k,verify,c,verify
for i in 1 2 3 4 5; do
    if [ $((i % 2)) = 1 ]; then order="base head"; else order="head base"; fi
    for s in $order; do one stock-$s-$i stock-$s $CASES; done
done
for s in base head; do one probe-$s probe-$s a1,a8,d4k,c,verify; done
echo SERIES-DONE
