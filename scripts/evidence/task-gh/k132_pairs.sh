#!/bin/bash
# K132: N alternating pairs of ONE workload, devel against branch (order flips every pair), one JSON line per run.
# usage: bash k132_pairs.sh DEVEL_TREE BRANCH_TREE OUTDIR WORKLOAD N [extra k132_load.py args]   (TMPDIR set by the caller)
set -u
dv=$1; br=$2; out=$3; w=$4; n=$5; shift 5
mkdir -p "$out/logs"; here=$(dirname "$0")
for i in $(seq 1 "$n"); do
  if [ $((i % 2)) = 1 ]; then order="dv br"; else order="br dv"; fi
  for side in $order; do
    t=$dv; [ $side = br ] && t=$br
    python3 "$here/k132_load.py" --tree "$t" --workload $w --label $w-$side-$i --keep "$out/logs" "$@" >> "$out/runs.out" 2>> "$out/runs.err"
  done
done
echo DONE >> "$out/runs.out"
