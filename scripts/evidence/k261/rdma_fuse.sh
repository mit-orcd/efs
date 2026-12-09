#!/bin/bash
# rdma_fuse.sh NAME new|rewrite   on the client (fcstor006): 10 GiB dd (1 MiB, conv=fsync) from a local file through the probe efs-fuse
# new: new file; rewrite: same file, conv=notrunc. One mount per call; the probe line prints when the mount ends.
name=$1 mode=$2
T=$HOME/k261-split-20261209 W=/tmp/k261fuse; B=$T/${CLISIDE:-probe}/efs-fuse SEED=172.16.223.57:21991
export TMPDIR=$W EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2
mkdir -p $W/mnt; OUT=$W/$name.log
[ -s $W/src.dat ] || { head -c 10737418240 /dev/urandom > $W/src.dat; }
cat $W/src.dat > /dev/null
$B $SEED $W/mnt >> $OUT 2>&1 < /dev/null; mountpoint -q $W/mnt || { echo MOUNT FAIL; tail -n 5 $OUT; exit 1; }
f=$W/mnt/big.dat; fl=excl; [ $mode = rewrite ] && fl=notrunc
t0=$(date -u +%FT%T.%3N); s0=$(date +%s.%N)
timeout 200 dd if=$W/src.dat of=$f bs=1M count=10240 conv=fsync,$fl status=none; rc=$?
s1=$(date +%s.%N); t1=$(date -u +%FT%T.%3N)
echo "rc=$rc secs=$(echo "$s1 - $s0" | bc) size=$(stat -c %s $f) start=$t0 end=$t1"
p=$(pgrep -f "^$B $SEED $W/mnt\$"); fusermount3 -u $W/mnt
for i in $(seq 600); do kill -0 $p 2>/dev/null || break; /bin/sleep 0.1; done
grep "k261probe client final" $OUT | tail -n 1 | sed 's/^[^ ]* //'
grep -iE "error|fail|refus|EIO" $OUT | grep -vE "dcache-pressure|session revoked|RDMA counters|k261probe" | head -n 3
rm -f $OUT
