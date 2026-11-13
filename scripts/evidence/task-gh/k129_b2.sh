#!/bin/bash
# K129 round 2 B2: run the continuous 4-thread workload N times on one tree, keeping the client and daemon logs.
# usage: bash k129_b2.sh TREE OUTDIR [N]   (on the test host; TMPDIR set by the caller)
# Any EBUSY or EIO prints an ERR line in OUTDIR/runs.err and "errors" > 0 in OUTDIR/runs.out: diagnose it from the kept logs.
set -u
tree=$1; out=$2; n=${3:-20}; here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$out/logs"
for i in $(seq 1 "$n"); do
  python3 "$here/k129_cost.py" --tree "$tree" --workload cont --label b2-$i --keep "$out/logs" >> "$out/runs.out" 2>> "$out/runs.err"
done
echo DONE >> "$out/runs.out"
