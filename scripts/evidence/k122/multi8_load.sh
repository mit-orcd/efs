#!/bin/bash
# K122: eight copies of multi8 at once (scripts/evidence/k386/eight.sh), two rounds, with the host's load. Put the tree at
# $R/t, apply scripts/evidence/k122/slow_report_print.py in it, run on a host with 24 cores and /data1/01; then
# rounds.py /data1/01/k122-store.
set -u
R=$HOME/orcd/scratch/efs/k122
export EFS_STORE_ROOT=/data1/01/k122-store EFS_PUT_TICKET_DBG=1 K122_KEEP=1
M=/tmp/efs/mounts/k122
mountpoint -q /data1/01 || exit 1
mkdir -p $M $EFS_STORE_ROOT
cd $R/t || exit 1
make libfuse LIBFUSE_VERSION=3.18.3 > $R/libfuse.log 2>&1 && make -j16 tests/faults/efsd efs-fuse efs-mgmt > $R/build.log 2>&1 || { echo BUILD-FAILED; exit 1; }
echo "cpus=$(nproc) foreign-efsd=$(ps -eo comm= | grep -c '^efsd$')"
for r in 1 2; do
  W=$M/r$r; mkdir -p $W
  echo "round $r load-before=$(cut -d' ' -f1-3 /proc/loadavg)"
  ( while sleep 10; do cut -d' ' -f1 /proc/loadavg; done ) > $R/load$r & L=$!
  sh scripts/evidence/k386/eight.sh $W > $R/eight$r.log 2>&1; rc=$?
  kill $L; wait $L 2>/dev/null
  echo "round $r rc=$rc load-max=$(sort -n $R/load$r | tail -1) load-after=$(cut -d' ' -f1 /proc/loadavg)"
  grep -a "longest call\|alone\|failed" $R/eight$r.log | sed 's/(tag.*timing only)//' | sed "s#$W/##"
done
echo DONE
