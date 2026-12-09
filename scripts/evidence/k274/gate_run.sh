#!/bin/sh
# K274 gate on amd (cases 1-5): gate_run.sh SIDE TREE RUN [CASE ...]   e.g. gate_run.sh head $T/head k274g-head-1 efault
# Stores and work files under /data1/efs/runs/RUN (a new name); raw output in $HOME/RUN.log (not committed).
# ROUNDS (default 100) and PORTS (default 23600-23699) are passed on. Remove /data1/efs/runs/RUN and the log afterwards by name.
set -eu
side=$1 tree=$2 run=$3; shift 3
mkdir /data1/efs/runs/"$run" /data1/efs/runs/"$run"/tmp
cd "$tree"
EFS_STORE_ROOT=/data1/efs/runs/$run TMPDIR=/data1/efs/runs/$run/tmp EFS_EVIDENCE_PORTS=${PORTS:-23600-23699} \
  K274G_ROUNDS=${ROUNDS:-100} python3 "$tree/scripts/evidence/k274/gate.py" "$tree" "$@" 2>&1 | sed "s/^K274G /K274G side=$side /" | tee "$HOME/$run.log"
