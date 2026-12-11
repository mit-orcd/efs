#!/bin/bash
# K256/K300 control on one host (run in screen): the fix only, seven mounts running the POSIX suite, three pairs of
# runs, each pair one run with both leaders on one member and one with them on two, alternating which comes first.
# A 4 KiB fdatasync() median before and after every run records the disk. k300_control.sh LOGDIR
B=$HOME/build/k256; L=$1; mkdir -p $L; : > $L/summary.txt
sync_ms() { python3 -c '
import os,time,sys; fd=os.open(sys.argv[1]+"/probe",os.O_WRONLY|os.O_CREAT,0o600); v=[]
for i in range(50):
    os.pwrite(fd,b"x"*4096,i*4096); t=time.monotonic(); os.fdatasync(fd); v.append((time.monotonic()-t)*1000)
v.sort(); os.unlink(sys.argv[1]+"/probe"); print("%.1f" % v[25])' $1; }
for r in 1 2 3; do
  m=$r; n=$(( r % 3 + 1 )); modes="together split"; [ $((r % 2)) = 0 ] && modes="split together"
  for mode in $modes; do
    S=/data1/efs/runs/k256-c$mode$r; W=/data1/efs/mounts/k256-c$mode$r; mkdir -p $S $W
    place=$m,$m; [ $mode = split ] && place=$m,$n
    before=$(sync_ms $S)
    (cd $B/fix && K300_PLACE=$place EFS_STORE_ROOT=$S timeout 900 python3 scripts/evidence/k300/placed_seven_clients.py \
       --work $W > $L/$mode-$r.log 2>&1); rc=$?
    echo "$mode run $r leaders=$place rc=$rc fdatasync_ms before=$before after=$(sync_ms $S) load=$(cut -d' ' -f1 /proc/loadavg)" >> $L/summary.txt
    grep '^VERDICT K21-suites' $L/$mode-$r.log | cut -c1-120 >> $L/summary.txt
    cat $W/results/m*.tsv 2>/dev/null | awk -F'\t' '$2=="FAIL"' | awk -F'\t' '{print $1"  "$3}' | sed -E 's/[0-9]{3,}/N/g' | sort | uniq -c | sort -rn | head -8 >> $L/summary.txt
    mkdir -p $L/$mode-$r.d; cp $W/results/m*.tsv $L/$mode-$r.d/ 2>/dev/null
    for f in $W/k21/n*.log $W/k21/m*.log; do [ -f $f ] && gzip -c $f > $L/$mode-$r.d/$(basename $f).gz; done
    $HOME/bin/edelete --force --delete $S > /dev/null; $HOME/bin/edelete --force --delete $W > /dev/null
  done
done
echo SERIES-DONE >> $L/summary.txt
