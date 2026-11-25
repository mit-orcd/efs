#!/bin/bash
# Throughput ceiling of the backing directory, outside EFS: fio, 16 jobs, 2 MiB sequential (ior easy
# shape) and 47008-byte sequential (ior hard shape), buffered with a final fsync and O_DIRECT.
# usage: disk_ceiling.sh DIR SIZE_PER_JOB   e.g. /tmp/efs-p1-fio 1g ; run on an otherwise idle host
set -euo pipefail
d=$1; sz=$2; mkdir -p "$d"
for bs in 2m 47008; do for direct in 0 1; do
  [ "$bs$direct" = 470081 ] && continue   # O_DIRECT needs aligned sizes: 47008 is not
  echo "== bs=$bs direct=$direct"
  fio --name=ceil --directory="$d" --rw=write --bs=$bs --size=$sz --numjobs=16 --direct=$direct \
      --ioengine=psync --end_fsync=1 --group_reporting | grep -E 'WRITE: bw=' || { echo "fio failed or printed no WRITE line (bs=$bs direct=$direct)" >&2; exit 1; }
  rm -f "$d"/ceil.*
done; done
rmdir "$d" 2>/dev/null
