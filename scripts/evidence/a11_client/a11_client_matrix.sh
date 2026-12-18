#!/usr/bin/env bash
set -uo pipefail
run=a11-client-20261218
log=/tmp/efs/logs/dcf100f2bae4/$run
mount=/tmp/efs/mounts/$run
mountpoint -q "$mount" || exit 1
for op in sequential-write random-write fsync sequential-read random-read; do
    for size in 4096 131072 1048576; do
        for streams in 1 8; do
            cell=$op-$size-$streams
            blocks=64
            timeout 120 python3 "$log/a11_client_workload.py" "$mount/$cell" "$op" "$size" "$streams" --direct --blocks "$blocks" >"$log/$cell.csv" 2>"$log/$cell.err"
            printf '%s %s\n' "$cell" "$?" >>"$log/matrix.tsv"
        done
    done
done
touch "$log/matrix.done"
