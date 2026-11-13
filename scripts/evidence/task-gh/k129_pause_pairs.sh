#!/bin/bash
# K129 round 2 B2 follow-up: N alternating pairs of ONE workload, devel against branch, logs kept.
# usage: bash k129_pause_pairs.sh DEVEL_TREE BRANCH_TREE OUTDIR WORKLOAD N   (TMPDIR set by the caller)
set -u
dv=$1; br=$2; out=$3; w=$4; n=$5; here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$out/logs"
for i in $(seq 1 "$n"); do
  if [ $((i % 2)) = 1 ]; then order="dv br"; else order="br dv"; fi
  for side in $order; do
    t=$dv; [ $side = br ] && t=$br
    python3 "$here/k129_cost.py" --tree "$t" --workload $w --label $w-$side-$i --keep "$out/logs" >> "$out/runs.out" 2>> "$out/runs.err"
  done
done
echo DONE >> "$out/runs.out"
