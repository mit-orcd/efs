#!/bin/bash
# Second-group gate, live lane (fstor007): the same build and live_gate.sh copy on head and base.
R=$HOME/orcd/scratch/efs/dce4e254f-second
grep -q ' /data1 ' /proc/mounts || { echo "no /data1 volume"; echo ALLDONE; exit 1; }
for t in head-live base-live; do
  c=$(cat $R/$t/.commit); W=/data1/efs/runs/dce4e254f-second/$t; M=/data1/efs/mounts/dce4e254f-second/$t
  mkdir -p $W $M $R/logs/$t || { echo ALLDONE; exit 1; }
  cd $R/$t || exit 1
  echo "$(date +%F_%T) host=$(hostname -s) tree=$t commit=$c build='make -j48 EFS_FAULTS=1 all tests/faults/efsd \$TEST_SPECIAL_BINS' cc=$(gcc -dumpfullversion) $(grep -m1 '^CFLAGS' Makefile)"
  sha256sum scripts/live_gate.sh tests/test_k262_stale_read.py
  { make -j48 EFS_FAULTS=1 all tests/faults/efsd && make -j48 EFS_FAULTS=1 $(make -pn EFS_FAULTS=1 2>/dev/null | sed -n "s/^TEST_SPECIAL_BINS = //p" | head -1); } > $R/logs/$t/build.log 2>&1 || { echo "build failed $t"; continue; }
  EFS_STORE_ROOT=$W TMPDIR=$M LIVE_GATE_OUT=$R/logs/$t EFS_SOURCE_ID=$c EFS_EVIDENCE_PORTS=35000-35499 timeout -k 30 3600 bash scripts/live_gate.sh > $R/logs/$t/gate.txt 2>&1
  echo "$t live rc=$? $(date +%T)"; cat $R/logs/$t/gate.txt | cut -c1-250
done
echo ALLDONE
