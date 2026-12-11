#!/bin/bash
# usage: build.sh <cand|devel> <full sha>
set -ex
N=$1; S=$2; D=$HOME/build/k300/$N
ID="EFS_GIT_ID=$S EFS_GIT_DESCRIBE=$S EFS_GIT_BRANCH=devel"
CLIENTS="tests/faults/symlink-replay-client tests/faults/flock-client tests/faults/mapttl-client tests/faults/fullwait-client"
cd $D/src
PYTHONNOUSERSITE=1 make libfuse
make -j16 $ID all efsd tests/faults/efsd $CLIENTS
mkdir -p $D/faults/deps && ln -sfn ../../src/deps/libfuse $D/faults/deps/libfuse
cd $D/faults && make -j16 $ID EFS_FAULTS=1 efsd efs-fuse efs-mgmt tests/faults/efsd $CLIENTS
sha256sum $D/src/efsd $D/src/efs-fuse $D/faults/efsd $D/faults/efs-fuse $D/faults/tests/faults/efsd
echo BUILD-OK
