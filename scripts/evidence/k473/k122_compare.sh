#!/bin/bash
# K473 latency comparison (docs/status/2026-12/k473-k122-latency-20261224.md). Run from the ORCD scratch copy:
#   ~/orcd/scratch/efs/k473cmp/run.sh STORE_ROOT
# The two trees are ~/orcd/scratch/efs/k473cmp/<commit>, each git archive of its commit, built with
#   make libfuse && make -j16 all efsd efs-fuse efs-mgmt   and   make -j8 tests/faults/efsd
# usage: k473_compare.sh STORE_ROOT
# ten rounds, base then head, of test_k122_same_chunk.py (default mode, whole), from the two prebuilt plain trees.
# Each run's output goes to $O/<arm>-<round>.out; log.txt records rc and wall time per run.
set -u
B=$HOME/orcd/scratch/efs/k473cmp
[ -n "${1:-}" ] || { echo "usage: k473run.sh STORE_ROOT"; exit 2; }
ST=$1/k473-$(date +%H%M%S)
mkdir -p "$ST/tmp" || exit 1
O=$B/runs/$(hostname -s)-$(basename "$ST"); mkdir -p "$O"
echo "host $(hostname -s) store $ST out $O" | tee -a "$O/log.txt"
for r in $(seq 1 10); do
  for arm in 867b3660daa0 e5c2371fa; do
    t0=$(date +%s)
    (cd "$B/$arm" && TMPDIR="$ST/tmp" EFS_STORE_ROOT="$ST" python3 tests/test_k122_same_chunk.py) > "$O/$arm-$r.out" 2>&1
    rc=$?
    echo "$arm round $r rc $rc wall $(( $(date +%s) - t0 ))s" | tee -a "$O/log.txt"
  done
done
echo RUNS-DONE | tee -a "$O/log.txt"
