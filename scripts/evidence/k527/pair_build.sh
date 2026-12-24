#!/bin/bash
# The three arms, each with k527/peak.py's stream samples; devel's tree also gives the EFS_FAULTS members.
# pair_build.sh DIR   (DIR under ~/orcd/scratch/efs, seen by both hosts; arms under DIR/arms)
set -eu
D=$1; H=$(cd "$(dirname "$0")" && pwd); G=$HOME/orcd/scratch/efs/efs-src.git
for p in devel:4d3318861a09a6d7ab2f0ff16f024544dcf2da78 bound:61883062b82330230259ad250509b87b83dfcb1c \
         step1:bc63de1f16e5521fd78d9ae6238e8e7193094f10; do
    n=${p%:*}; c=${p#*:}; T=$D/src-$n
    [ ! -e $T ] || { echo "exists $T"; exit 1; }
    mkdir -p $T $D/arms/$n
    git -C $G archive $c | tar -x -C $T
    (cd $T && python3 $H/pair_peak.py && make -j32 FUSE_ROOTS=$HOME/efs/libfuse EFS_GIT_ID=${c:0:12} all tests/faults/efsd > $D/build-$n.log 2>&1)
    cp $T/efs-fuse $D/arms/$n/
    echo "BUILD ok $n $c"
done
