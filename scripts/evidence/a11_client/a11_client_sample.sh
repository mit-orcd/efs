#!/usr/bin/env bash
set -uo pipefail
run=a11-client-20261218
log=/tmp/efs/logs/dcf100f2bae4/$run
mount=/tmp/efs/mounts/$run
pid=$(cat "$log/mount.pid")
for op in sequential-write random-write fsync sequential-read random-read; do
    cell=cpu-$op-1048576-8
    perf record -q -e cpu-clock:u -F 199 -g -p "$pid" -o "$log/$cell.perf" >"$log/$cell.perf.log" 2>&1 &
    sampler=$!
    timeout 90 python3 "$log/a11_client_workload.py" "$mount/$cell" "$op" 1048576 8 --direct --blocks 128 >"$log/$cell.csv" 2>"$log/$cell.err"
    driver_rc=$?
    if kill -0 "$sampler" 2>/dev/null; then kill -INT "$sampler"; fi
    wait "$sampler"
    sampler_rc=$?
    perf report --stdio --no-children -i "$log/$cell.perf" --sort symbol --percent-limit 1 >"$log/$cell.report" 2>&1
    printf '%s %s %s %s\n' "$cell" "$driver_rc" "$sampler_rc" "$?" >>"$log/cpu.tsv"
done
touch "$log/cpu.done"
