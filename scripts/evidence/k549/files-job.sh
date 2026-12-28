#!/bin/bash
# usage: files-job.sh SHA OLD, R = the run directory: builds both trees from the shared source repository and runs
# files.py over TCP and over RDMA (mlx5_0). Removes nothing.
set -u
export TMPDIR=$R/tmp EFS_STORE_ROOT=$R/store EFS_MOUNT_ROOT=/data1/efs/mounts/$(basename $R) EFS_EVIDENCE_PORTS=23100-23999
mkdir -p $TMPDIR $EFS_STORE_ROOT $EFS_MOUNT_ROOT
G=$HOME/orcd/scratch/efs/efs-src.git
tree() { c=$2; git -C $G cat-file -e "$c^{commit}" 2>/dev/null || c=src/${2:0:12}-tree
  mkdir -p $R/$1 && git -C $G archive $c | tar -x -C $R/$1; [ -f $R/$1/Makefile ] || { echo "no source for $2"; exit 1; }; }
tree new $1; tree old $2
( cd $R/new && nice make -j8 all > $R/build-new.log 2>&1 ); echo "build-new rc=$?"
( cd $R/old && nice make -j8 all tests/faults/efsd > $R/build-old.log 2>&1 ); echo "build-old rc=$?"
for tr in tcp rdma; do
  if [ $tr = rdma ]; then dev=mlx5_0; else dev=; fi
  env EFS_TRANSPORT=$tr ${dev:+EFS_RDMA_DEV=$dev} timeout -s INT -k 60 1800 python3 $R/new/scripts/evidence/k549/files.py $R/old > $R/files-$tr.log 2>&1
  echo "files-$tr rc=$?"
done
echo "mounts left: $(grep -c -- "$EFS_MOUNT_ROOT" /proc/mounts)"; echo done
