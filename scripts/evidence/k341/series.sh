#!/bin/bash
# K341: alternate runs of scripts/evidence/k341/run.sh on two trees (DEVEL_SRC, HEAD_SRC), N pairs, 100 ms delay.
# Usage: series.sh DEVEL_SRC HEAD_SRC N OUTDIR. One summary file per run in OUTDIR (kept outside Git); the run
# directories are removed after each run. The case's verdict is its EXIT (0 = stat() inside 5 s).
set -u
dev=$1 head=$2 n=$3 out=$4
mkdir -p "$out"
for i in $(seq "$n"); do
  for t in devel head; do
    src=$dev; [ $t = head ] && src=$head
    run=k341-$t-$i
    "$src/scripts/evidence/k341/run.sh" "$run" 100 split > "$out/$t-$i.full" 2>&1
    { echo "tree=$t run=$i src=$src"; grep -E '^(READ_TIMEOUT_TOTAL|EXIT|AssertionError)' "$out/$t-$i.full"; } > "$out/$t-$i.txt"
    "$HOME/bin/edelete" --force --delete "/data1/efs/runs/$run" >/dev/null 2>&1
    "$HOME/bin/edelete" --force --delete "/data1/efs/mounts/$run" >/dev/null 2>&1
    echo "$t $i: $(grep -E '^(READ_TIMEOUT_TOTAL|EXIT)' "$out/$t-$i.txt" | tr '\n' ' ')"
  done
done
echo SERIES_DONE
