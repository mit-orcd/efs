#!/bin/bash
# host.sh S LISTNAME: unpack S, build once, then the rows. Removes nothing.
set -u
S=$1 L=$2 C=${1:0:12}
export R=/data1/05/104l2-c60d
[ ! -e $R/tree ] || { echo "NOTRUN $R/tree exists"; exit 2; }
mkdir -p $R/tree $R/tree62 $R/stores $R/tmp $R/c3logs /tmp/efs/mounts/104l2 || exit 2
git -C ~/orcd/scratch/efs/efs-src.git archive src/$C-tree | tar -x -C $R/tree
[ $L = C ] && git -C ~/orcd/scratch/efs/efs-src.git archive src/$C-tree | tar -x -C $R/tree62
export EFS_GIT_ID=$C EFS_GIT_DESCRIBE=$C EFS_GIT_BRANCH=gate101 EFS_SOURCE_ID=$S PYTHONDONTWRITEBYTECODE=1
export EFS_STORE_ROOT=$R/stores TMPDIR=$R/tmp EFS_MOUNT_ROOT=/tmp/efs/mounts/104l2 EFS_TRANSPORT=tcp
cd $R/tree
echo "$(date +%s) start build-$L $(hostname -s)" >>$R/times.txt
make -j16 all tests/faults/efsd tests/faults/symlink-replay-client tests/faults/flock-client tests/faults/fullwait-client >$R/build.log 2>&1 || { echo BUILDFAIL; exit 1; }
echo "$(date +%s) end build-$L $(hostname -s)" >>$R/times.txt
for b in efsd efs-fuse efs-mgmt; do f=$b; [ -x $f ] || f=bin/$b; echo "BUILD $(hostname -s) $($f --version 2>/dev/null | head -1) $(sha256sum $f | cut -c1-16)"; done
ROW_LIMIT=1800 bash $R/rows.sh $R $R/$L.list
