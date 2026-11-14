#!/bin/bash
# usage: hd_san.sh TREE LABEL -- tests/sanitizer_check.sh asan then tsan on ~/efs-taskHD/TREE; logs ~/efs-artifacts/taskHD-20261114/LABEL-*.out
T=${1:-v1}; L=${2:-san}
A=$HOME/efs-artifacts/taskHD-20261114
export TMPDIR=$HOME/efs-taskHD/tmp/$L; mkdir -p $TMPDIR
cd $HOME/efs-taskHD/$T
for m in asan tsan; do
  EFS_SAN_LOGDIR=$A/$L-$m bash tests/sanitizer_check.sh $m > $A/$L-$m.out 2>&1
  echo "rc=$?" >> $A/$L-$m.out
done
echo done > $A/$L.done
