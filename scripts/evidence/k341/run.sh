#!/bin/bash
# K341: one run of the stat()-beside-creates case with every efsd fdatasync()/fsync() delayed, then the members'
# read-timeout counts (leader, no round pending). Run on the test host from a tree built with
# `make all tests/faults/efsd`. Usage: run.sh RUN SYNC_MS [together|split]
# RUN names /data1/efs/runs/RUN (stores) and /data1/efs/mounts/RUN (work dirs and mounts); remove both afterwards
# with edelete --force --delete. Prints READ_TIMEOUT lines, then the case's verdict and EXIT.
set -u
RUN=$1 MS=$2 PLACE=${3:-split}
cd "$(dirname "$0")/../../.."
mkdir -p "/data1/efs/runs/$RUN" "/data1/efs/mounts/$RUN"
gcc -O2 -shared -fPIC -o "/data1/efs/runs/$RUN/syncdelay.so" scripts/evidence/k341/syncdelay.c -ldl || exit 2
EFS_STORE_ROOT=/data1/efs/runs/$RUN TMPDIR=/data1/efs/mounts/$RUN EFS_TRANSPORT=tcp EFS_READ_PROF=1 \
  K341_SYNC_MS=$MS LD_PRELOAD=/data1/efs/runs/$RUN/syncdelay.so \
  timeout -k 10 240 python3 scripts/evidence/k185/gate_ports.py scripts/evidence/k341/read_timeouts.py "$PLACE"
echo "EXIT $?"
