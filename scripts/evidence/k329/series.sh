#!/bin/bash
# K329: RUNS runs of the K236 stat() case with the metadata leaders split, beside load.py.
# Usage, from a tree built with `make all tests/faults/efsd`: series.sh RUNS CPUPROCS WRITERS OUT
# Needs EFS_STORE_ROOT (the run's /data1 directory) and TMPDIR (work directories and mounts).
# A failed run keeps its work and store directories; OUT/<run>.out names them.
# With SYNCMS=/path/syncms.so, OUT/<run>.sync holds the members' fdatasync() durations in ms.
set -u
runs=$1 cpus=$2 writers=$3 out=$4
mkdir -p "$out" "$EFS_STORE_ROOT/load"
python3 scripts/evidence/k329/load.py "$EFS_STORE_ROOT/load" "$cpus" "$writers" &
load=$!
trap 'kill $load; wait $load' EXIT
sleep 30   # the load average and pressure figures are of the load, not of its start
state() { echo "$1 $(date -u +%FT%TZ) load=$(cut -d' ' -f1-3 /proc/loadavg) cpu: $(head -1 /proc/pressure/cpu) io: $(tail -1 /proc/pressure/io)"; }
for i in $(seq "$runs"); do
    { state BEFORE
      K329_SYNC_LOG="$out/$i.sync" LD_PRELOAD="${SYNCMS:-}" timeout -k 10 180 python3 scripts/evidence/k185/gate_ports.py scripts/evidence/k236/stat_beside_times.py split
      echo "EXIT $?"
      [ -z "${SYNCMS:-}" ] || python3 scripts/evidence/k329/pct.py "$out/$i.sync"
      state AFTER
    } > "$out/$i.out" 2>&1
    echo "run $i: $(grep -E '^(STAT|EXIT|LEADERS|fdatasync)' "$out/$i.out" | tr '\n' ' ')"
done
echo DONE
