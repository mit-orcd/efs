#!/bin/bash
# one build script for both trees, in parallel; the commit is on every line
# CELL_W, CELL_SUF, CELL_NEW as in cell.py
W=${CELL_W:-~/orcd/scratch/efs/compat101}
SUF=${CELL_SUF:-compat101}
NEW=${CELL_NEW:-5d9f52c40}
one() { c=$1; cd ~/orcd/scratch/efs/$c-$SUF || exit 1
  { make -j12 EFS_GIT_ID=$c EFS_GIT_DESCRIBE=$c EFS_GIT_BRANCH=compat101 efsd efs-fuse efs-mgmt 2>&1; echo "make rc=$?"; sha256sum efsd efs-fuse efs-mgmt; } | sed "s/^/[$c] /" > $W/build-$c.log; }
one d6c2a095ec2a & one $NEW & wait
echo ALLDONE > $W/build.done
