#!/bin/bash
# usage: build_arm.sh NAME  (tree already extracted at $BASE/NAME); same make line for every arm
BASE=$HOME/orcd/scratch/efs/k465load
T=$BASE/$1
cd $T || exit 2
make libfuse LIBFUSE_VERSION=3.18.3 > libfuse.log 2>&1 || { echo "BUILD $1 libfuse failed"; exit 3; }
make -j8 all tests/faults/efsd > build.log 2>&1
rc=$?
grep -E '^(cc|gcc|\S*/gcc) ' build.log | sed -E 's/ -o [^ ]+//' | sort > flags.txt
echo "BUILD $1 rc=$rc flags_sha=$(sha256sum flags.txt | cut -c1-16) lines=$(wc -l < flags.txt) efsd=$(md5sum efsd 2>/dev/null | cut -c1-12) efs-fuse=$(md5sum efs-fuse 2>/dev/null | cut -c1-12) cap=$(grep -o 'EFS_SERVER_MAX_CONNS [0-9]*' src/server/server_internal.h)"
exit $rc
