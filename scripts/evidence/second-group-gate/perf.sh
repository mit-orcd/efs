#!/bin/bash
# Second-group gate, quiet host: K262 counted (30 runs a tree, alternating) then 12x8 load pairs.
# perf.sh STOREDIR TMPDIRBASE    (STOREDIR on the data volume, TMPDIRBASE under the host's mount root)
R=$HOME/orcd/scratch/efs/dce4e254f-second; W=$1; M=$2; L=$R/logs/perf
mkdir -p $W $M $L || { echo ALLDONE; exit 1; }
for t in head-perf base-perf; do cp $R/k387_cap_cell.py $R/$t/tests/; (cd $R/$t && make -j48 all tests/faults/efsd > $L/build-$t.log 2>&1); echo "$(date +%F_%T) host=$(hostname -s) built $t commit=$(cat $R/$t/.commit) rc=$? 'make -j48 all tests/faults/efsd' cc=$(gcc -dumpfullversion) $(grep -m1 '^CFLAGS' $R/$t/Makefile) load=$(cut -d' ' -f1-3 /proc/loadavg)"; done
for i in $(seq 1 30); do
  for t in $([ $((i%2)) = 1 ] && echo base-perf head-perf || echo head-perf base-perf); do
    (cd $R/$t && EFS_STORE_ROOT=$W TMPDIR=$M EFS_EVIDENCE_PORTS=35000-35499 python3 tests/test_k262_same_mount.py > $L/k262-$t-$i.log 2>&1); rc=$?
    echo "k262 run=$i $t rc=$rc $(grep -aoh 'reads=[0-9]* torn=[0-9]*' $L/k262-$t-$i.log | head -1) notrun=$(grep -c NOTRUN $L/k262-$t-$i.log) load=$(cut -d' ' -f1 /proc/loadavg)"
  done
done
export K387_MOUNTS=12 K387_WRITERS=8
for i in 1 2 3 4 5; do
  for t in $([ $((i%2)) = 1 ] && echo base-perf head-perf || echo head-perf base-perf); do
    o=$W/load-$t-$i
    (cd $R/$t && EFS_STORE_ROOT=$W TMPDIR=$M timeout 900 python3 tests/k387_cap_cell.py stock $i $o > $L/load-$t-$i.log 2>&1); rc=$?
    cp $o/result.json $L/load-$t-$i.json 2>/dev/null
    echo "load pair=$i $t rc=$rc load=$(cut -d' ' -f1 /proc/loadavg)"; grep -a '^LATE' $L/load-$t-$i.log | cut -c1-200
    python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print("  ", {k:d[k] for k in ("errors","mounts_refused","slowest_s","slowest_by_op","readback_exact","readback_total","mount_marked_down")})' $L/load-$t-$i.json
  done
done
echo ALLDONE
