#!/bin/bash
# level2-105 copy of level2-104/host.sh: unpack COMMIT, build once, run the rows of LIST (paths.list) with rows.sh.
# Usage: host.sh COMMIT RUNDIR LIST   (RUNDIR new or absent; e.g. /data1/efs/runs/lvl2 on node9900)
# Env: RDMA_DEV and RDMA_IP for the RDMA rows (the RDMA device of THIS host: node9900 and fstor007 have mlx5_0).
# Mounts go under /data1/efs/mounts/<run> for a RUNDIR in /data1/efs/runs, else /tmp/efs/mounts/<basename>. Removes nothing.
set -u
SD=$(cd "$(dirname "$0")" && pwd)
S=${1:?usage: host.sh COMMIT RUNDIR LIST} R=${2:?RUNDIR} L=${3:?LIST}
C=${S:0:12}
[ ! -e "$R/tree" ] || { echo "NOTRUN $R/tree exists"; exit 2; }
case $R in /data1/efs/runs/*) M=/data1/efs/mounts/$(basename "$R") ;; *) M=/tmp/efs/mounts/$(basename "$R") ;; esac   # node9900: /tmp/efs is another user's
mkdir -p "$R/tree" "$R/stores" "$R/tmp" "$M" || exit 2
git -C ~/orcd/scratch/efs/efs-src.git archive src/$C-tree | tar -x -C "$R/tree" || exit 2
export EFS_GIT_ID=$C EFS_GIT_DESCRIBE=$C EFS_GIT_BRANCH=level2-105 EFS_SOURCE_ID=$S PYTHONDONTWRITEBYTECODE=1
export EFS_STORE_ROOT=$R/stores TMPDIR=$R/tmp EFS_MOUNT_ROOT=$M EFS_TRANSPORT=tcp
export RDMA_DEV=${RDMA_DEV:-} RDMA_IP=${RDMA_IP:-}
export L105=$SD RUNDIR=$R   # the level2-105 cells are run from the checkout of this script, not from the tree
cd "$R/tree" || exit 2
echo "$(date +%s) start build $(hostname -s)" >>"$R/times.txt"
make -j16 all tests/faults/efsd tests/faults/symlink-replay-client tests/faults/flock-client tests/faults/fullwait-client >"$R/build.log" 2>&1 || { echo BUILDFAIL; exit 1; }
echo "$(date +%s) end build $(hostname -s)" >>"$R/times.txt"
for b in efsd efs-fuse efs-mgmt; do f=$b; [ -x $f ] || f=bin/$b; echo "BUILD $(hostname -s) $(./$f --version 2>/dev/null | head -1) $(sha256sum $f | cut -c1-16)"; done
ROW_LIMIT=${ROW_LIMIT:-1800} bash "$SD/../level2-104/rows.sh" "$R" "$L"
