#!/bin/bash
# K171 stall series: the 32-appender stress, alternated over built trees under ~/efs-k171, order rotating each
# round, 30 rounds. A tree is dropped after <stop> stalls (0: never). Resumable: a run already in the summary
# is skipped. Each run is one mount_run.sh (300 s at most). Every tree needs this commit's
# scripts/evidence/task-gh/k137_shared.py and scripts/evidence/k171/txid_census.py beside its own binaries.
#   usage: stall_series.sh <series name> <stop> <tree>...      (in screen; then stall_table.py)
# Output: ~/efs-k171/logs/<series>/summary.txt and done; client output logs/mount/<series>-<tree>-<round>.out;
# the stores and the stack capture of a failed run under logs/<series>/<tree>-<round>/.
name=$1 stop=$2; shift 2; all=("$@"); n=${#all[@]}
[ "$n" -gt 0 ] || { echo "usage: $0 <series name> <stop> <tree>..." >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd); root=$HOME/efs-k171; L=$root/logs/$name; mkdir -p "$L"; export EFS_OPID_STATS=1
for r in $(seq 1 30); do
  for k in $(seq 0 $((n - 1))); do
    src=${all[$(((r + k) % n))]}
    grep -q "^$src $r " "$L/summary.txt" 2>/dev/null && continue
    stalls=$(grep -c "^$src [0-9]* STALL" "$L/summary.txt" 2>/dev/null)
    [ "$stop" -gt 0 ] && [ "${stalls:-0}" -ge "$stop" ] && continue
    d=$L/$src-$r; mkdir -p "$d"
    K137_KEEP=$d K137_WATCH=$d/capture timeout 280 bash "$here/mount_run.sh" "$name-$src-$r" "$src" \
      timeout 220 python3 scripts/evidence/task-gh/k137_shared.py --mounts 1 --threads 32 --files 32 --seconds 45 --pause 0 >/dev/null 2>&1
    rc=$?; o=$root/logs/mount/$name-$src-$r.out
    verdict=$(grep -o 'VERDICT.*' "$o" | head -1); why=$(cat "$d/capture/why.txt" 2>/dev/null)
    if [ -n "$why" ] || [ "$verdict" != "VERDICT PASS" ]; then state=STALL; else state=ok; fi
    echo "$src $r $state | ${verdict:-no verdict} | $(grep -o 'records [0-9]*; per thread min/max [0-9/]*; slow calls (>2 s) [0-9]* longest call [0-9.]* s' "$o") | rc=$rc load $(cut -d' ' -f1 /proc/loadavg) | ${why:-no trigger}" >>"$L/summary.txt"
  done
done
echo done >"$L/done"
