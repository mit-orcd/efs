#!/usr/bin/env bash
set -euo pipefail
base=/tmp/efs/mounts/a11client-wrap
log=/tmp/efs/logs/dcf100f2bae4-a11client-wrap/a11client-wrap
for variant in plain wrapped; do mountpoint -q "$base-$variant"; done
for size in 4096 131072 1048576; do
    for op in fsync sequential-write random-write sequential-read random-read; do
        for streams in 1 8; do
            for round in 1 2 3; do
                for variant in plain wrapped; do
                    cell=$op-$size-$streams-r$round-$variant
                    timeout 120 python3 "$log/a11_client_workload.py"                         "$base-$variant/$cell" "$op" "$size" "$streams" --direct --blocks 16                         >"$log/$cell.csv" 2>"$log/$cell.err" && rc=0 || rc=$?
                    printf '%s %s\n' "$cell" "$rc" >>"$log/matrix.tsv"
                done
            done
        done
    done
done
touch "$log/matrix.done"
