#!/bin/bash
# posix.sh S tcp|rdma RUNDIR MOUNTROOT [DEV IP]: level 2's four POSIX suites (and identity) once. Removes nothing.
set -u
S=$1 T=$2 R=$3 M=$4 C=${1:0:12}
[ ! -e $R/tree ] || { echo "NOTRUN $R/tree exists"; exit 2; }
mkdir -p $R/tree $R/stores $R/tmp $M || exit 2
git -C ~/orcd/scratch/efs/efs-src.git archive src/$C-tree | tar -x -C $R/tree || exit 2
export EFS_GIT_ID=$C EFS_GIT_DESCRIBE=$C EFS_GIT_BRANCH=gate101 EFS_SOURCE_ID=$S PYTHONDONTWRITEBYTECODE=1
export EFS_STORE_ROOT=$R/stores TMPDIR=$R/tmp EFS_MOUNT_ROOT=$M
cd $R/tree
echo "$(date +%s) start posix-$T $(hostname -s)" >>$R/times.txt
make -j16 all efsd efs-fuse efs-mgmt tests/faults/efsd >$R/build.log 2>&1 || { echo BUILDFAIL; exit 1; }
efsd_v=$(./efsd --version | head -1); echo "BUILD $(hostname -s) $efsd_v"
extra=(); [ $T = rdma ] && extra=(--rdma-dev $5 --rdma-ip $6)
rc=0; python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-3 --candidate $C \
    --work $R/q/w --out $R/q/o --gates identity,posix-core,posix-extras,posix-2client,posix-durability "${extra[@]}" >$R/qualify.out 2>&1 || rc=$?
echo "$(date +%s) end posix-$T $(hostname -s)" >>$R/times.txt
tail -12 $R/qualify.out
echo "QUALIFYDONE rc=$rc"
