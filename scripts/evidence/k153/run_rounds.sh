#!/bin/bash
# run_rounds.sh OUTDIR ROUNDS SECONDS WORKLOAD TREE...   (WORKLOAD: pressure | plain)
# Each round runs every tree once on a fresh private 3-member TCP loopback cluster
# (ports 17800+, never 17432-17435), the order rotated by one per round, so each tree
# meets every position. pressure: 4 writers of 1 MiB under a 32 MiB client budget
# (pressure_load.py). plain: O_APPEND writes then reads, default budget (plain_load.py).
set -u
OUT=$1; ROUNDS=$2; SEC=$3; WL=$4; shift 4; TREES=("$@"); N=${#TREES[@]}
mkdir -p "$OUT"
export W125_ADDR=127.0.0.1 W125_TRANSPORT=tcp FUSE_LIBDIR=${FUSE_LIBDIR:-$HOME/z5-fuse/lib64} TMPDIR=${TMPDIR:-/tmp}
if [ "$WL" = pressure ]; then export EFS_DCACHE_HARD_BYTES=33554432 EFS_DCACHE_DRAIN_BYTES=33554432; else unset EFS_DCACHE_HARD_BYTES EFS_DCACHE_DRAIN_BYTES; fi
HERE=$(cd "$(dirname "$0")" && pwd); LOAD=$HERE/${WL}_load.py
one() { # label tree
  local run=/tmp/efs-k153-run-$$ T=$2
  rm -rf $run; "$T/scripts/evidence/w125/w125_p0_cluster.sh" start "$T" $run 17800 > "$OUT/$1.start.txt" 2>&1 || { cat "$OUT/$1.start.txt"; return 1; }
  uptime > "$OUT/$1.uptime"
  local pid; pid=$(pgrep -f "efs-fuse.*$run/mnt" | head -1)
  python3 "$LOAD" $run/mnt "$SEC" "$pid" "$OUT/$1.json" > /dev/null
  grep -c "dcache-pressure live" $run/logs/fuse.log > "$OUT/$1.entries" 2>/dev/null
  "$T/scripts/evidence/w125/w125_p0_cluster.sh" stop "$T" $run > "$OUT/$1.stop.txt" 2>&1; ~/bin/edelete --force --delete $run > /dev/null 2>&1
}
for r in $(seq 0 $((ROUNDS-1))); do
  for k in $(seq 0 $((N-1))); do
    i=$(( (k + r) % N )); one "r${r}-$(basename "${TREES[$i]}")" "${TREES[$i]}"
  done
done
echo done > "$OUT/DONE"
