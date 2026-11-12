#!/bin/bash
# Task GH stall hunt, on intel2: bash -s NAME COMMIT < stall_build.sh, after
#   git archive COMMIT | ssh intel2 'mkdir -p ~/efs-taskGH/NAME/src && tar -x -C ~/efs-taskGH/NAME/src'
# Makes the fault tree as a copy of src, then builds efsd efs-fuse efs-mgmt in src and (EFS_FAULTS=1) in faults.
set -eu
name=$1; id=$2; W=$HOME/efs-taskGH/$name; export TMPDIR=$HOME/efs-taskGH/tmp; mkdir -p $TMPDIR
rm -rf $W/faults; cp -a $W/src $W/faults
for t in src faults; do
  f=""; [ $t = faults ] && f="EFS_FAULTS=1"
  (cd $W/$t && make -j8 $f EFS_GIT_ID=$id EFS_GIT_DESCRIBE=g${id:0:9} EFS_GIT_BRANCH=stall efsd efs-fuse efs-mgmt > $W/build-$t.log 2>&1 && sha256sum efsd efs-fuse efs-mgmt | cut -c1-16,65- | tr '\n' ' ' && echo " $t built")
done
