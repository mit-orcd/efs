#!/bin/bash
# run.sh NAME plain|hooks [verify]   on the client: 10 GiB dd+fsync to a new file on a fresh mount
name=$1 mode=$2 verify=$3
W=/tmp/k260st MNT=/tmp/k260st/mnt SRC=/tmp/k260st/src.dat OUT=/tmp/k260st/$name SEED=172.16.223.62:1991
B=$HOME/k260st/src/efs-fuse; [ $mode = hooks ] && B=$HOME/k260st/hooked/efs-fuse
export TMPDIR=$W EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2
mkdir -p $MNT; mkdir -m 700 $OUT || exit 1
mnt() { K26X_DIR=$1 $B $SEED $MNT >>$OUT/fuse.log 2>&1 </dev/null || return 1; mountpoint -q $MNT; }
umnt() { p=$(pgrep -f "^$B $SEED $MNT\$"); fusermount3 -u $MNT; for i in $(seq 600); do kill -0 $p 2>/dev/null || return 0; /bin/sleep 0.1; done; echo "fuse $p still alive"; return 1; }
mnt $OUT || { echo MOUNT FAIL; tail -5 $OUT/fuse.log; exit 1; }
cat $SRC >/dev/null
echo "name=$name mode=$mode utc=$(date -u +%T) load=$(cut -d' ' -f1-3 /proc/loadavg)"
f=$MNT/$name.dat
t0=$(date +%s.%N)
timeout -k 10 105 dd if=$SRC of=$f bs=1M count=10240 conv=fsync,excl status=none; rc=$?
t1=$(date +%s.%N)
echo "rc=$rc secs=$(echo "$t1 - $t0" | bc) size=$(stat -c %s $f) ino=$(stat -c %i $f)"
umnt || exit 1
[ $rc = 0 ] || exit 1
echo "client log: pressure=$(grep -c dcache-pressure $OUT/fuse.log) other_error_lines=$(grep -iE 'error|fail|refus|EIO' $OUT/fuse.log | grep -vcE 'dcache-pressure|session revoked at unmount')"
if [ $mode = hooks ]; then for e in $OUT/ev.*; do [ -e $e ] || continue; python3 $HOME/k260st/reduce.py $e; break; done; fi
if [ -n "$verify" ]; then mnt $OUT && { cmp $SRC $f && echo "bytes after remount: identical" || echo "bytes after remount: DIFFER"; umnt; }; fi
