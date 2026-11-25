#!/bin/bash
# Throughput ceiling of the backing directory, outside EFS: fio, 16 jobs, 2 MiB sequential (ior easy
# shape) and 47008-byte sequential (ior hard shape), buffered with a final fsync and O_DIRECT.
# usage: disk_ceiling.sh EXISTING_PARENT SIZE_PER_JOB; run on an otherwise idle host
# Only an exclusively created child is used. Keep failed-run files for investigation.
set -euo pipefail
parent=$(cd -- "$1" && pwd -P); sz=$2
d=$(mktemp -d "$parent/efs-fio.XXXXXXXX")
readonly d
echo "fio run directory: $d" >&2
trap 'rc=$?; if [ "$rc" -ne 0 ]; then echo "fio failed; retained run directory: $d" >&2; fi' EXIT
for bs in 2m 47008; do for direct in 0 1; do
  [ "$bs$direct" = 470081 ] && continue   # O_DIRECT needs aligned sizes: 47008 is not
  echo "== bs=$bs direct=$direct"
  fio --name=ceil --directory="$d" --rw=write --bs=$bs --size=$sz --numjobs=16 --direct=$direct \
      --ioengine=psync --end_fsync=1 --group_reporting | grep -E 'WRITE: bw=' || { echo "fio failed or printed no WRITE line (bs=$bs direct=$direct)" >&2; exit 1; }
  rm -f -- "$d"/ceil.*
done; done
# read ceiling, O_DIRECT (buffered reads of fresh files would measure the page cache)
fio --name=ceil --directory="$d" --rw=write --bs=2m --size=$sz --numjobs=16 --direct=1 --ioengine=psync --end_fsync=1 --group_reporting >/dev/null
echo "== read bs=2m direct=1"
fio --name=ceil --directory="$d" --rw=read --bs=2m --size=$sz --numjobs=16 --direct=1 --ioengine=psync --group_reporting | grep -E 'READ: bw=' || { echo "fio read failed" >&2; exit 1; }
rm -f -- "$d"/ceil.*
rmdir -- "$d"
