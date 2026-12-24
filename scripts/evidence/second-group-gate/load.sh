#!/bin/bash
# Item 5: 12 mounts x 8 writers, default connection limit, five alternating pairs, host held alone.
R=$HOME/orcd/scratch/efs/dce4e254f-second; W=/data1/04/dce4e254f-second/load; M=/tmp/efs/mounts/dce4e254f-second-load; L=$R/logs/load
grep -q ' /data1/04 ' /proc/mounts || { echo "no /data1/04 volume"; echo ALLDONE; exit 1; }
mkdir -p $W $M $L || { echo ALLDONE; exit 1; }
for d in /sys/class/infiniband/*; do echo "rdma device $(basename $d) link=$(cat $d/ports/1/link_layer) state=$(cat $d/ports/1/state) rate=$(cat $d/ports/1/rate)"; done
for a in head base; do t=$a-load; mkdir $R/$t && tar xzf $R/$([ $a = head ] && echo head2 || echo base).tar.gz -C $R/$t && cp $R/$([ $a = head ] && echo head2 || echo base-perf)/.commit $R/$t/ && cp $R/k387_cap_cell.py $R/$t/tests/ || { echo ALLDONE; exit 1; }
  (cd $R/$t && make -j48 all tests/faults/efsd > $L/build-$t.log 2>&1); r=$?; echo "$(date +%F_%T) host=$(hostname -s) built $t commit=$(cat $R/$t/.commit) rc=$r 'make -j48 all tests/faults/efsd' cc=$(gcc -dumpfullversion)"; done
export K387_MOUNTS=12 K387_WRITERS=8
for i in 1 2 3 4 5; do
  for t in $([ $((i%2)) = 1 ] && echo base-load head-load || echo head-load base-load); do
    o=$W/$t-$i; l0=$(cut -d' ' -f1 /proc/loadavg)
    (cd $R/$t && EFS_STORE_ROOT=$W TMPDIR=$M timeout 900 python3 tests/k387_cap_cell.py stock $i $o > $L/$t-$i.log 2>&1); rc=$?
    cp $o/result.json $L/$t-$i.json 2>/dev/null
    echo "load pair=$i $t rc=$rc load=$l0..$(cut -d' ' -f1 /proc/loadavg)"; grep -a '^LATE' $L/$t-$i.log | cut -c1-200
    python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print("  ", {k:d[k] for k in ("errors","mounts_refused","slowest_s","slowest_by_op","readback_exact","readback_total","mount_marked_down")}, "opens", d["by_call"]["open"]["n"], "mounts", len({o[0] for o in d["ops"]}), "writers", len({(o[0],o[1]) for o in d["ops"]}))' $L/$t-$i.json
    echo "   rdma-lines: $(grep -rahi 'rdma' $o/c 2>/dev/null | sed 's/^[0-9T:.Z-]* //' | sort | uniq -c | sort -rn | head -3 | cut -c1-120 | tr '\n' '|')"
  done
done
echo ALLDONE
