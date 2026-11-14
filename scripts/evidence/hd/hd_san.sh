#!/bin/bash
A=$HOME/efs-artifacts/taskHD-20261114
export TMPDIR=$HOME/efs-taskHD/tmp/san; mkdir -p $TMPDIR
cd $HOME/efs-taskHD/v1
for m in asan tsan; do
  EFS_SAN_LOGDIR=$A/san-$m bash tests/sanitizer_check.sh $m > $A/san-$m.out 2>&1
  echo "rc=$?" >> $A/san-$m.out
done
echo done > $A/san.done
