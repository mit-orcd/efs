#!/bin/bash
# stat3.sh NAME plain[64]  (all.sh RUNNER=stat3.sh): 32 files of 64 MiB, then three mounts of one client each running 32 stat() threads
# for 20 s at once: over different files, then over one file. Prints each as "row NAME rc=0 rate=SUM".
name=$1 mode=$2
W=/tmp/k260st SRC=/tmp/k260st/src.dat OUT=/tmp/k260st/$name SEED=${SEED:?}
B=$HOME/k260st/src${mode#plain}/efs-fuse S=$HOME/k260st/statrate
export TMPDIR=$W EFS_TRANSPORT=${TR:-rdma} EFS_RDMA_DEV=mlx5_2
mkdir -m 700 $OUT || exit 1; bad=0
M() { echo $W/mnt$1; }
mnt() { mkdir -p $(M $1); $B $SEED $(M $1) >>$OUT/fuse$1.log 2>&1 </dev/null && mountpoint -q $(M $1) || { echo MOUNT FAIL; exit 1; }; }
umnt() { fusermount3 -u $(M $1) || exit 1; }
echo "name=$name mode=$mode utc=$(date -u +%T) load=$(cut -d' ' -f1-3 /proc/loadavg)"
mnt 1; for i in $(seq 0 31); do dd if=$SRC of=$(M 1)/m$i bs=1M skip=$((i*64)) count=64 conv=fsync status=none || bad=1; done
mnt 2; mnt 3
run() { local kind=$1 tot=0; for k in 1 2 3; do files=$(for i in $(seq 0 31); do echo $(M $k)/m$i; done)
  if [ $kind = same ]; then files=$(M $k)/m0; fi
  timeout -k 5 120 $S 32 20 $kind $files > $OUT/$kind$k.log 2>&1 & done; wait
  for k in 1 2 3; do tot=$((tot + $(sed -n 's/stat_per_s=//p' $OUT/$kind$k.log))); done; echo "row stat3$kind rc=0 rate=$tot"; }
run diff; run same; run diff
for k in 1 2 3; do umnt $k; done
exit $bad
