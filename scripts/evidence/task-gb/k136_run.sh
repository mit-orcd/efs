#!/bin/bash
# usage: divA.sh TREE SECS RUN ROTATE
D=$HOME/efs-artifacts/taskGB-20261113-divergence/$3
mkdir -p $D; rm -f $D/freeze $D/dump
export TMPDIR=$HOME/efs-taskGB/tmp EFS_DUMP_DIR=$D K133_ROTATE=$4
cd $HOME/efs-taskGB/$1
python3 scripts/evidence/task-gb/k133_divergence.py $2 8 > $D/growth.log 2>&1
echo done > $D/orch.log
