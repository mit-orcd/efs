#!/bin/bash
# usage: [WRITES=2] run8.sh TREE TAG N STORE_DIR MOUNT_DIR : eight copies of the K282 shrink case at once, one cluster
# each, ports 24000-24799. TREE is built (efsd, efs-fuse); with instr.py applied the round times are printed too.
# STORE_DIR is on the data volume and must exist; this run's subdirectory of it is deleted at the end.
TREE=$(cd "$1" && pwd) TAG=$2 N=$3
R=$4/$TAG M=$5/$TAG
mkdir -p $R $M
echo "== $TAG tree=$TREE N=$N WRITES=${WRITES:-9} start load $(cut -d' ' -f1-3 /proc/loadavg)"
for i in 0 1 2 3 4 5 6 7; do
  EFS_STORE_ROOT=$R EFS_EVIDENCE_PORTS=$((24000+i*100))-$((24099+i*100)) ONLY=2 N=$N WRITES=${WRITES:-9} \
    timeout 1500 python3 $(dirname "$(readlink -f "$0")")/../k280/shrink.py $TREE $R/s$i $M/m$i > $M/out$i.txt 2>&1 &
done
sleep 30; echo "mid load $(cut -d' ' -f1-3 /proc/loadavg)"
wait
echo "end load $(cut -d' ' -f1-3 /proc/loadavg)"
for i in 0 1 2 3 4 5 6 7; do
  L=$M/m$i/logs-v2
  lead=$(for n in 1 2 3; do grep -ho 'group=[02] became leader' $L/n$n.log 2>/dev/null | sed "s/became leader/n$n/"; done | tr '\n' ' ')
  echo "copy $i leaders: $lead mount: n1"
  grep -E 'shrink|retry|Error' $M/out$i.txt
done
python3 - $M <<'PY'
import re, sys, glob, collections
by = collections.defaultdict(list)
for f in glob.glob(sys.argv[1] + '/m*/logs-v2/n*.log'):
    for l, p, ms in re.findall(r'k282-round lanes=(\d+) passes=(\d+) ms=(\d+)', open(f, errors='replace').read()):
        by[int(l)].append((int(ms), int(p)))
for l in sorted(by):
    ms = sorted(x[0] for x in by[l]); ps = sorted(x[1] for x in by[l])
    print('round lanes=%d n=%d ms median=%d p90=%d max=%d passes median=%d max=%d' % (
        l, len(ms), ms[len(ms)//2], ms[len(ms)*9//10], ms[-1], ps[len(ps)//2], ps[-1]))
PY
cat $M/m*/logs-v2/n*.log | grep -o "k282-apply.*" | sed "s/.*us=//" | sort -n | awk '{a[NR]=$1} END {if (NR) print "sweep apply us over 1000: n=" NR " median=" a[int((NR+1)/2)] " max=" a[NR]}'
~/bin/edelete --force --delete $R > /dev/null
