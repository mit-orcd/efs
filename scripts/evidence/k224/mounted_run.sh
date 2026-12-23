#!/bin/bash
# mounted_run.sh <arm> <variant> <name> <rounds> [K224_DIRTY] (run beside build.sh as run.sh): one witness.py series. Stores, TMPDIR and TSan logs under
# K224_RUNS, mounts under K224_MOUNTS (defaults: fstor007), results on ORCD scratch. Nothing is deleted (EFS_RUN_RM=:).
set -u
arm=$1 v=$2 name=$3 rounds=$4 dirty=${5:-0}
D=${K224_D:-$HOME/orcd/scratch/efs/bb5531370e26-a5dcbd9c-k224}
vol=${K224_VOL:-/data1} mnts=${K224_MOUNTS:-/data1/efs/mounts/k224-a5dcbd9c}
R=${K224_RUNS:-/data1/efs/runs/k224-a5dcbd9c}/$arm-$name
OUT=$D/out
mountpoint -q "$vol" || { echo "DONE $arm-$name: $vol not mounted"; exit 1; }
mkdir -p "$R/stores" "$R/tmp" "$R/tsan" "$OUT" "$mnts" || exit 1
ulimit -n 16384
env EFS_STORE_ROOT="$R/stores" TMPDIR="$R/tmp" EFS_MOUNT_ROOT="$mnts" \
    EFS_EVIDENCE_PORTS=19400-19499 EFS_RUN_RM=: K224_DIRTY="$dirty" \
    ASAN_OPTIONS=detect_leaks=0 UBSAN_OPTIONS=print_stacktrace=1 \
    TSAN_OPTIONS="halt_on_error=0 detect_deadlocks=0 log_path=$R/tsan/t" \
    python3 "$HOME/orcd/scratch/efs/bb5531370e26-a5dcbd9c-k224/src/scripts/evidence/k224/witness.py" "$D/h/$arm-$v" "$OUT/$arm-$name" "$rounds" >"$OUT/$arm-$name.txt" 2>&1
rc=$?
cp "$R"/tsan/t.* "$OUT/$arm-$name/" 2>/dev/null
echo "DONE $arm-$name rc=$rc $(grep '^DONE' "$OUT/$arm-$name.txt")"
