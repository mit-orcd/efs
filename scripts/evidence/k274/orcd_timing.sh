#!/bin/bash
# K274 gate case 7 from the Mac: 8 alternating pairs of (aligned rewrite, 10 GiB read), client on fstor007, members from
# orcd_cluster.sh (SEED = member 1's ip:port). usage: orcd_timing.sh SEED   (RUNS="1 2 .." to change the pairs)
O=${ORCD:-/Users/mike/git/efs/.claude/coord-scripts/orcd}
H=$(dirname "$0")/timing_host.sh
for i in ${RUNS:-1 2 3 4 5 6 7 8}; do
    if [ $((i % 2)) = 0 ]; then order="head base"; else order="base head"; fi
    for side in $order; do
        $O fstor007 "env ONLY=a READ=1 W=\$HOME/k274g RUN=k274g-run T=/tmp/k274g-run SEEDF=/tmp/k274g-run/seed EFS_RDMA_DEV=mlx5_0 bash -c 'echo $1 > /tmp/k274g-run/seed; timeout 1500 bash -s -- run $side $side$i'" < "$H" 2>&1 | grep -v 'bashrc\|hostname'
        [ ${PIPESTATUS[0]} = 0 ] || { echo "STOP at $side$i"; exit 1; }
    done
done
echo SERIES-DONE
