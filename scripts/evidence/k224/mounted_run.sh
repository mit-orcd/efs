#!/bin/bash
# mounted_run.sh <arm> <variant> <name> <rounds> [K224_DIRTY] (run beside build.sh as run.sh): one witness.py series on fstor007. Stores, TMPDIR and TSan
# logs under /data1/efs/runs, mounts under /data1/efs/mounts, results on ORCD scratch. Nothing is deleted (EFS_RUN_RM=:).
set -u
arm=$1 v=$2 name=$3 rounds=$4 dirty=${5:-0}
D=$HOME/orcd/scratch/efs/bb5531370e26-a5dcbd9c-k224
R=/data1/efs/runs/k224-a5dcbd9c/$arm-$name
OUT=$D/out
mountpoint -q /data1 || { echo "DONE $arm-$name: /data1 not mounted"; exit 1; }
mkdir -p "$R/stores" "$R/tmp" "$R/tsan" "$OUT" /data1/efs/mounts/k224-a5dcbd9c || exit 1
ulimit -n 16384
env EFS_STORE_ROOT="$R/stores" TMPDIR="$R/tmp" EFS_MOUNT_ROOT=/data1/efs/mounts/k224-a5dcbd9c \
    EFS_EVIDENCE_PORTS=19400-19499 EFS_RUN_RM=: K224_DIRTY="$dirty" \
    ASAN_OPTIONS=detect_leaks=0 UBSAN_OPTIONS=print_stacktrace=1 \
    TSAN_OPTIONS="halt_on_error=0 detect_deadlocks=0 log_path=$R/tsan/t" \
    python3 "$D/src/scripts/evidence/k224/witness.py" "$D/h/$arm-$v" "$OUT/$arm-$name" "$rounds" >"$OUT/$arm-$name.txt" 2>&1
rc=$?
cp "$R"/tsan/t.* "$OUT/$arm-$name/" 2>/dev/null
echo "DONE $arm-$name rc=$rc $(grep '^DONE' "$OUT/$arm-$name.txt")"
