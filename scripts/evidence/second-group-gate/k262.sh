#!/bin/bash
# Item 4: K262 counted, 30 runs a tree, alternating on one host. Head 2ef293559e62, base afccb6613.
R=$HOME/orcd/scratch/efs/dce4e254f-second; W=/data1/04/dce4e254f-second/k262; M=/tmp/efs/mounts/dce4e254f-second-k262; L=$R/logs/k262
grep -q ' /data1/04 ' /proc/mounts || { echo "no /data1/04 volume"; echo ALLDONE; exit 1; }
mkdir -p $W $M $L || { echo ALLDONE; exit 1; }
for t in head2 base-perf; do (cd $R/$t && make -j48 all tests/faults/efsd > $L/build-$t.log 2>&1); r=$?; echo "$(date +%F_%T) host=$(hostname -s) built $t commit=$(cat $R/$t/.commit) rc=$r 'make -j48 all tests/faults/efsd' cc=$(gcc -dumpfullversion) $(grep -m1 '^CFLAGS' $R/$t/Makefile)"; done
for i in $(seq 1 30); do
  for t in $([ $((i%2)) = 1 ] && echo base-perf head2 || echo head2 base-perf); do
    l0=$(cut -d' ' -f1 /proc/loadavg)
    (cd $R/$t && EFS_STORE_ROOT=$W TMPDIR=$M EFS_EVIDENCE_PORTS=35000-35499 python3 tests/test_k262_same_mount.py > $L/$t-$i.log 2>&1); rc=$?
    echo "k262 run=$i $t rc=$rc $(grep -aoh 'reads=[0-9]* torn=[0-9]* version_changes=[0-9]*' $L/$t-$i.log | head -1) notrun=$(grep -c NOTRUN $L/$t-$i.log) load=$l0..$(cut -d' ' -f1 /proc/loadavg)"
  done
done
echo ALLDONE
