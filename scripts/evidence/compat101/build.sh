#!/bin/bash
# one build script for both trees, in parallel; the commit is on every line
W=~/orcd/scratch/efs/compat101
one() { c=$1; cd ~/orcd/scratch/efs/$c-compat101 || exit 1
  { make -j12 EFS_GIT_ID=$c EFS_GIT_DESCRIBE=$c EFS_GIT_BRANCH=compat101 efsd efs-fuse efs-mgmt 2>&1; echo "make rc=$?"; sha256sum efsd efs-fuse efs-mgmt; } | sed "s/^/[$c] /" > $W/build-$c.log; }
one d6c2a095ec2a & one 5d9f52c40 & wait
echo ALLDONE > $W/build.done
