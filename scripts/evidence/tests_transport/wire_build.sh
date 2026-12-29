#!/bin/bash
# The two trees of the wire run, on a held host, in a screen: wire_build.sh TREE_REF COMMIT12
# tree/: plain build, every cell. tree-paths/: fault build with the K401 counter patch, for the path lines only.
ref=${1:?tree ref} c=${2:?commit} B=$HOME/orcd/scratch/efs/wire-$2
for t in tree tree-paths; do
  mkdir -p $B/$t && cd $B/$t && git -C $HOME/orcd/scratch/efs/efs-src.git archive $ref | tar -x || exit 1
  flags=; [ $t = tree-paths ] && { python3 scripts/evidence/k401/count_map.py || exit 1; flags=EFS_FAULTS=1; }
  (make libfuse && EFS_GIT_ID=$c EFS_GIT_DESCRIBE=$c EFS_GIT_BRANCH=wire nice make -j8 $flags efsd efs-fuse efs-mgmt) > $B/build-$t.log 2>&1
  echo "BUILD $t rc=$?"; sha256sum efsd efs-fuse | cut -c1-12,65-
done
