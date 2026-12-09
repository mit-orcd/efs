#!/bin/bash
# K274 timing series from the machine that holds the ORCD socket. Members: two on fcstor012, two on fcstor013 (RDMA
# mlx5_2), client on fcstor012. RUNS="1 2 ... 20" XENV="ONLY=u NOREAD=1" for the 20-pair unaligned series. Trees base/ and head/ built in ~/k274b there; start the members and run raft-mkfs first.
O=${ORCD:-/Users/mike/git/efs/.claude/coord-scripts/orcd}
H=$(dirname "$0")/timing_host.sh
n=0
for i in ${RUNS:-1 2 3 4 5 check}; do
    # the side that goes first alternates
    case $i in check) order="base head" ;; *) if [ $((i % 2)) = 0 ]; then order="head base"; else order="base head"; fi ;; esac
    for side in $order; do
        env=; [ $i != check ] || env=CHECK=1
        $O fcstor012 "$env ${XENV:-} timeout 1200 bash -s -- run $side $side$i" < "$H" 2>&1 | grep -v bashrc
        [ ${PIPESTATUS[0]} = 0 ] || { echo "STOP at $side$i"; exit 1; }
    done
done
echo SERIES-DONE
