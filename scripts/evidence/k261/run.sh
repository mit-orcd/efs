#!/bin/bash
# run.sh NAME [verify]   on fstor007: diagnostic client, 10 GiB dd+fsync, then the PUT phase snapshot
name=$1 verify=$2
W=/tmp/k261-ab B=/tmp/k261-ab/cli/efs-fuse MNT=/tmp/k261-ab/mnt SRC=/tmp/k261-ab/src.dat OUT=/tmp/k261-ab/$name
SEED=172.16.223.65:1991 SOURCE=a80c3fc708f6642dc490359b9e2cf4cb81a29dd7
export TMPDIR=$W EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2
mkdir -p $MNT; mkdir -m 700 $OUT || exit 1
mnt() { EFS_PUT_PHASE_PATH=$1 $B $SEED $MNT >>$OUT/fuse.log 2>&1 </dev/null || return 1; mountpoint -q $MNT; }
fpid() { pgrep -f "^$B $SEED $MNT\$"; }
umnt() { p=$(fpid); fusermount3 -u $MNT; for i in $(seq 600); do kill -0 $p 2>/dev/null || return 0; /bin/sleep 0.1; done; echo "fuse $p still alive"; return 1; }
other() { echo "load=$(cut -d' ' -f1-3 /proc/loadavg) other_fuse=$(ps -eo etime=,times=,args= | grep '[e]fs-fuse' | grep -v 1991 | awk '{print $1"/"$2"s"}' | tr '\n' ' ')"; }
leaders() { timeout 30 $HOME/k261-ab-20261207/base/efs-mgmt raft-status $SEED 2>/dev/null | grep -m1 -o 'leaders .*'; }
mnt $OUT/phases || { echo MOUNT FAIL; tail -5 $OUT/fuse.log; exit 1; }
cat $SRC >/dev/null
echo "name=$name before: $(other) $(leaders)"
f=$MNT/$name.dat
t0=$(date +%s.%N)
timeout -k 10 105 dd if=$SRC of=$f bs=1M count=10240 conv=fsync,excl status=none; rc=$?
t1=$(date +%s.%N)
echo "rc=$rc secs=$(echo "$t1 - $t0" | bc) size=$(stat -c %s $f) log_err_lines=$(grep -ciE 'error|fail|refus|EIO' $OUT/fuse.log)"
python3 $W/cli/scripts/soak/put_phase_snapshot.py $OUT/phases --reader $W/put-phase-read --pid $(fpid) --source $SOURCE --binary-sha256 $(sha256sum $B | cut -c1-64) > $OUT/snap.json; echo snap_rc=$?
echo "after: $(other) $(leaders)"
umnt || exit 1
if [ -n "$verify" ]; then mnt $OUT/phases2 && { cmp $SRC $f && echo "bytes after remount: identical" || echo "bytes after remount: DIFFER"; umnt; }; fi
