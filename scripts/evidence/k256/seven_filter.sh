#!/bin/bash
# K256: seven_filter.py on one host, the fix and devel builds alternating, six runs each. In screen, on the host with
# the trees ~/build/k256/{fix,devel}: seven_filter.sh TEST OUT.jsonl LOGDIR [--split]
T=$1; OUT=$2; L=$3; shift 3; B=$HOME/build/k256; mkdir -p $L; : > $OUT
for r in 1 2 3 4 5 6; do for b in fix devel; do
  S=/data1/efs/runs/k256-f$b$r; W=/data1/efs/mounts/k256-f$b$r; mkdir -p $S $W
  echo "$b $r fdatasync_ms=$(python3 -c '
import os,time,sys; fd=os.open(sys.argv[1]+"/probe",os.O_WRONLY|os.O_CREAT,0o600); v=[]
for i in range(50):
    os.pwrite(fd,b"x"*4096,i*4096); t=time.monotonic(); os.fdatasync(fd); v.append((time.monotonic()-t)*1000)
v.sort(); os.unlink(sys.argv[1]+"/probe"); print("%.1f" % v[25])' $S)" >> $L/summary.txt
  (cd $B/$b && EFS_STORE_ROOT=$S timeout 900 python3 scripts/evidence/k256/seven_filter.py --work $W --filter $T --leader $(( (r - 1) % 3 + 1 )) "$@" > $L/$b-$r.out 2> $L/$b-$r.err)
  python3 -c 'import json,sys; r=json.loads(sys.stdin.read().strip().splitlines()[-1]); r["build"]=sys.argv[1]; r["run"]=int(sys.argv[2]); print(json.dumps(r))' $b $r < $L/$b-$r.out >> $OUT 2>/dev/null || echo "$b $r no result" >> $L/summary.txt
  tail -1 $OUT >> $L/summary.txt
  $HOME/bin/edelete --force --delete $S > /dev/null; $HOME/bin/edelete --force --delete $W > /dev/null
done; done
echo SERIES-DONE >> $L/summary.txt
