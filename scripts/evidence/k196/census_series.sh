#!/bin/bash
# K196: K171's one-mount stress (32 appenders, 45 s, three members on one host) alternated over two built trees
# under ~/efs-k196 (final, dev), then its census of node-issued ids shared by two transactions (member 1's log).
# Both trees carry scripts/evidence/task-gh/k137_shared.py and scripts/evidence/k171/txid_census.py of branch
# claude/k171-close-deadline-75ee53, and private ports. Each run is under 300 s; leftovers are stopped by exact pid.
#   usage: census_series.sh <rounds>
root=$HOME/efs-k196; L=$root/logs/series; mkdir -p "$L" "$root/tmp"; export TMPDIR=$root/tmp EFS_OPID_STATS=1
leftovers() { for p in /proc/[0-9]*; do e=$(readlink "$p/exe" 2>/dev/null); case $e in "$root"/*) echo "${p#/proc/}";; esac; done; }
mounts() { awk -v r="$root/" 'index($2, r)==1 {print $2}' /proc/mounts; }
for r in $(seq 1 "$1"); do
  order="dev final"; [ $((r % 2)) = 0 ] && order="final dev"
  for t in $order; do
    [ -z "$(leftovers)$(mounts)" ] || { echo "$t $r: leftovers before the run, stopping" | tee -a "$L/summary.txt"; exit 2; }
    d=$L/$t-$r; mkdir -p "$d"; o=$d/out.txt
    (cd "$root/$t" && K137_KEEP=$d K137_WATCH=$d/capture timeout --foreground -s INT --kill-after=20 220 \
      python3 scripts/evidence/task-gh/k137_shared.py --mounts 1 --threads 32 --files 32 --seconds 45 --pause 0 >"$o" 2>&1)
    rc=$?
    for p in $(leftovers); do echo "$t $r leftover pid=$p" >>"$L/summary.txt"; kill -TERM "$p"; timeout 10 tail --pid="$p" -f /dev/null || kill -KILL "$p"; done
    for m in $(mounts); do echo "$t $r leftover mount $m" >>"$L/summary.txt"; fusermount3 -u "$m" || fusermount3 -uz "$m"; done
    echo "$t $r rc=$rc | $(grep -o 'VERDICT.*' "$o" | head -1) | $(grep -o '^k137: records [0-9]*' "$o") | $(grep -o 'ids [0-9]*; shared [0-9]*' "$o") | $(grep -o 'most records under one (id, shard) [0-9]*' "$o") | $(cat "$d/capture/why.txt" 2>/dev/null)" | tee -a "$L/summary.txt"
  done
done
