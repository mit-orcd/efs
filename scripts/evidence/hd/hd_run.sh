#!/bin/bash
# usage: hd_run.sh TREE LABEL N TEST [ARGS...]  -- N copies at once; logs and rc in ~/efs-artifacts/taskHD-20261114/
T=$1; L=$2; N=$3; shift 3
A=$HOME/efs-artifacts/taskHD-20261114
export TMPDIR=$HOME/efs-taskHD/tmp/$L; mkdir -p $TMPDIR
cd $HOME/efs-taskHD/$T
pids=()
for i in $(seq 1 $N); do
  ( python3 "$@" > $A/$L-$i.log 2>&1; echo "rc=$?" >> $A/$L-$i.log ) &
  pids+=($!)
done
wait
echo done > $A/$L.done
