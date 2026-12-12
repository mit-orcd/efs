#!/bin/bash
# K341 fast-disk check, no shim: N alternating pairs of fast_disk.py on two trees (DEVEL_SRC, HEAD_SRC).
# Usage: fast_series.sh write|stat ARG DEVEL_SRC HEAD_SRC N OUTDIR. The summary lines go to OUTDIR/<tree>-<i>.txt
# (outside Git); run directories are removed after each run. First pair order alternates with the pair number.
set -u
mode=$1 arg=$2 dev=$3 head=$4 n=$5 out=$6
mkdir -p "$out"
for i in $(seq "$n"); do
  order="devel head"; [ $((i % 2)) = 0 ] && order="head devel"
  for t in $order; do
    src=$dev; [ $t = head ] && src=$head
    run=k341f-$mode-$t-$i
    mkdir -p "/data1/efs/runs/$run" "/data1/efs/mounts/$run"
    ( cd "$src" && EFS_STORE_ROOT=/data1/efs/runs/$run TMPDIR=/data1/efs/mounts/$run EFS_TRANSPORT=tcp EFS_READ_PROF=$([ $mode = stat ] && echo 1 || echo 0) \
        timeout -k 10 300 python3 scripts/evidence/k185/gate_ports.py scripts/evidence/k341/fast_disk.py "$mode" "$arg" ) > "$out/$t-$i.full" 2>&1
    echo "EXIT $?" >> "$out/$t-$i.full"
    { echo "tree=$t pair=$i"; grep -E '^(WRITE_GIBS|STAT_N|READ_TIMEOUT_TOTAL|EXIT|AssertionError)' "$out/$t-$i.full"; } > "$out/$t-$i.txt"
    "$HOME/bin/edelete" --force --delete "/data1/efs/runs/$run" >/dev/null 2>&1
    "$HOME/bin/edelete" --force --delete "/data1/efs/mounts/$run" >/dev/null 2>&1
    echo "$t $i: $(grep -E '^(WRITE_GIBS|STAT_N|READ_TIMEOUT_TOTAL|EXIT)' "$out/$t-$i.txt" | tr '\n' ' ')"
  done
done
echo SERIES_DONE
