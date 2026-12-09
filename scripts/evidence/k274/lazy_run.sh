#!/bin/sh
# K274 load inside write(): the checks of the December 9 section, on a Linux host with FUSE and a built tree.
# usage: lazy_run.sh TREE RUN     TREE built with: make EFS_FUSE_PREFIX= EFS_FAULTS=1 all tests/faults/efsd
#        RUN is a new directory name; stores go to /data1/efs/runs/RUN, mounts under /tmp/RUN (both must not exist).
# Raw output stays in $HOME/RUN.log (not committed). Remove both directories and the log by name afterwards.
set -eu
tree=$1 run=$2
mkdir /data1/efs/runs/"$run" /tmp/"$run"
cd "$tree"
python3 tests/test_k274_lazy_load.py
EFS_STORE_ROOT=/data1/efs/runs/$run TMPDIR=/tmp/$run EFS_EVIDENCE_PORTS=${PORTS:-23500-23599} \
  K274_ROUNDS=${ROUNDS:-200} python3 tests/test_k274_lazy_two_mounts.py > "$HOME/$run.log" 2>&1
tail -12 "$HOME/$run.log"
