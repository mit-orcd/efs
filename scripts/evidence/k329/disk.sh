#!/bin/bash
# K329: series.sh with no CPU load, beside fio on the stores' volume: JOBS buffered sequential writers of 4 GiB each,
# 1 MiB writes, fdatasync() every SYNC writes (0: never). Needs the environment series.sh needs; SYNCMS for the p99.
# Usage: disk.sh RUNS JOBS SYNC OUT
set -u
runs=$1 jobs=$2 sync=$3 out=$4
mkdir -p "$EFS_STORE_ROOT/fio" "$out"
fio --name=k329 --directory="$EFS_STORE_ROOT/fio" --rw=write --bs=1M --size=4G --numjobs="$jobs" --ioengine=psync \
    --fdatasync="$sync" --time_based --runtime=3600 --group_reporting --output="$out/fio.txt" &
fio=$!
trap 'kill $fio; wait $fio' EXIT
"$(dirname "$0")/series.sh" "$runs" 0 0 "$out"
