#!/bin/bash
# K129 round 2 measurement: alternate DEVEL and BRANCH trees, N pairs per workload (pause, cont, shared).
# usage: bash k129_r2.sh DEVEL_TREE BRANCH_TREE OUTDIR [N]   (on the test host; TMPDIR set by the caller)
# One JSON line per run in OUTDIR/runs.out (rate, errors, errnos, slowest call, REPORT count); ERR lines and the
# kept client/daemon logs of every run under OUTDIR/logs. Pair order alternates (devel first on odd pairs).
set -u
dv=$1; br=$2; out=$3; n=${4:-6}; here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$out/logs"
for w in pause cont shared; do
  for i in $(seq 1 "$n"); do
    if [ $((i % 2)) = 1 ]; then order="dv br"; else order="br dv"; fi
    for side in $order; do
      t=$dv; [ $side = br ] && t=$br
      python3 "$here/k129_cost.py" --tree "$t" --workload $w --label $w-$side-$i --keep "$out/logs" >> "$out/runs.out" 2>> "$out/runs.err"
    done
  done
done
echo DONE >> "$out/runs.out"
