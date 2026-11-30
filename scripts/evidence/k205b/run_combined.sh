#!/bin/sh
# sh run_combined.sh <out dir> <tree with both K205 fixes> <tree with the path b fix only> <ports lo-hi>
# K205's stopped-member matrix (scripts/evidence/k205/run_matrix.sh of the first tree), 4 leader placements with member 3
# stopped, 3 rounds, the two trees in turn at each placement, one cluster at a time; then count_forwards.py and
# matrix_table.py. Both trees need tests/faults/efsd built after K205's trace_forward.py, and the second tree a copy of
# the first one's scripts/evidence/k205/. EFS_RDMA_DEV and EFS_K205_RM (tree delete command) pass through.
out=$1 comb=$2 bonly=$3 ports=$4
here=$(cd "$(dirname "$0")" && pwd)
export EFS_TRANSPORT=rdma
for k in 1 2 3; do
  for p in 1:3:3 3:1:3 2:3:3 3:2:3; do
    for arm in comb bonly; do
      [ $arm = comb ] && tree=$comb || tree=$bonly
      sh "$comb/scripts/evidence/k205/run_matrix.sh" "$tree" "$out/tmp-$arm" "$ports" 1 "$p" | grep -v -e LISTENERS -e ALL-DONE
      tag=stall-$(echo $p | tr : -)
      mkdir -p "$out/$arm"
      mv "$out/tmp-$arm/$tag-1" "$out/$arm/$tag-$k"
    done
  done
done
for arm in comb bonly; do echo "== $arm"; python3 "$comb/scripts/evidence/k205/count_forwards.py" "$out/$arm"; done
python3 "$here/matrix_table.py" "$out"
echo "LISTENERS-END $(ss -ltnH | awk '{print $4}' | grep -cE ":(192[0-9][0-9])\$")"
echo ALL-DONE
