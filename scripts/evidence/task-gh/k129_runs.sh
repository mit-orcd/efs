#!/bin/bash
# K129 round 3: N runs of ONE workload on ONE tree, logs kept.
# usage: bash k129_runs.sh TREE OUTDIR WORKLOAD N [LABEL]   (TMPDIR set by the caller)
set -u
tree=$1; out=$2; w=$3; n=$4; lab=${5:-run}; here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$out/logs"
for i in $(seq 1 "$n"); do
  python3 "$here/k129_cost.py" --tree "$tree" --workload $w --label $w-$lab-$i --keep "$out/logs" >> "$out/runs.out" 2>> "$out/runs.err"
done
echo DONE >> "$out/runs.out"
