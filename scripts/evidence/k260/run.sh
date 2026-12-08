#!/bin/bash
# run.sh NAME base|head plain|strace|hooks [verify]   on the client: 10 GiB dd+fsync to a new file on a fresh mount
name=$1 side=$2 mode=$3 verify=$4
W=/tmp/k260ab MNT=/tmp/k260ab/mnt SRC=/tmp/k260ab/src.dat OUT=/tmp/k260ab/$name
SEED=172.16.223.66:1991
B=$HOME/k260ab/$side/efs-fuse; [ $mode = hooks ] && B=$HOME/k260ab/h$side/efs-fuse
export TMPDIR=$W EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2
mkdir -p $MNT; mkdir -m 700 $OUT || exit 1
mnt() { K26X_DIR=$1 $B $SEED $MNT >>$OUT/fuse.log 2>&1 </dev/null || return 1; mountpoint -q $MNT; }
umnt() { p=$(pgrep -f "^$B $SEED $MNT\$"); fusermount3 -u $MNT; for i in $(seq 600); do kill -0 $p 2>/dev/null || return 0; /bin/sleep 0.1; done; echo "fuse $p still alive"; return 1; }
other() { echo "load=$(cut -d' ' -f1-3 /proc/loadavg) other_fuse=$(ps -eo etime=,times=,args= | grep '[e]fs-fuse' | grep -v 1991 | awk '{print $1"/"$2"s"}' | tr '\n' ' ')"; }
mnt $OUT || { echo MOUNT FAIL; tail -5 $OUT/fuse.log; exit 1; }
cat $SRC >/dev/null
echo "name=$name side=$side mode=$mode utc=$(date -u +%T) before: $(other)"
f=$MNT/$name.dat
T=(); [ $mode = strace ] && T=(strace -qq -T -e trace=write,fsync,close -o $OUT/dd.strace)
t0=$(date +%s.%N)
timeout -k 10 105 "${T[@]}" dd if=$SRC of=$f bs=1M count=10240 conv=fsync,excl status=none; rc=$?
t1=$(date +%s.%N)
echo "rc=$rc secs=$(echo "$t1 - $t0" | bc) size=$(stat -c %s $f) ino=$(stat -c %i $f) after: $(other)"
umnt || exit 1
[ $rc = 0 ] || exit 1
echo "client log: pressure=$(grep -c dcache-pressure $OUT/fuse.log) other_error_lines=$(grep -iE 'error|fail|refus|EIO' $OUT/fuse.log | grep -vcE 'dcache-pressure|session revoked at unmount')"
grep -iE 'error|fail|refus|EIO' $OUT/fuse.log | grep -vE 'dcache-pressure|session revoked at unmount' | head -3
if [ $mode = strace ]; then python3 - $OUT/dd.strace <<'PY'
import re,sys
w=[];other={}
for l in open(sys.argv[1]):
    m=re.match(r'(\w+)\((\d+).*= (-?\d+).*<([\d.]+)>',l)
    if not m: continue
    call,fd,ret,t=m.group(1),int(m.group(2)),int(m.group(3)),float(m.group(4))
    if call=='write' and ret==1048576: w.append(t)
    elif call in ('fsync','close') and fd==1: other[call]=other.get(call,0)+t
w.sort();q=lambda p:w[min(len(w)-1,int(p*len(w)))]*1e3
print("write n=%d total_s=%.2f p50_ms=%.2f p95_ms=%.2f p99_ms=%.2f max_ms=%.0f ge2ms_n=%d ge2ms_s=%.2f fsync_s=%.3f close_s=%.3f"%(len(w),sum(w),q(.5),q(.95),q(.99),w[-1]*1e3,sum(x>=.002 for x in w),sum(x for x in w if x>=.002),other.get('fsync',0),other.get('close',0)))
PY
rm -f $OUT/dd.strace; fi
if [ $mode = hooks ]; then for e in $OUT/ev.*; do [ -e $e ] || continue; python3 $HOME/k260ab/reduce260.py $e $B; rm -f $e; break; done; fi
if [ -n "$verify" ]; then mnt $OUT && { cmp $SRC $f && echo "bytes after remount: identical" || echo "bytes after remount: DIFFER"; umnt; }; fi
