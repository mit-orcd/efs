#!/bin/bash
# usage: run_d3.sh TAG   (on a test host, in screen; tree at $TREE, built; raw output to ~/efs-artifacts/q1-20261124/TAG)
# Runs only the d3-efs-load gate on loopback-3 with per-query log and server stage trace on.
set -u
TAG=$1; TREE=${TREE:-/tmp/efs-q1-tree}; A=~/efs-artifacts/q1-20261124/$TAG; D=/tmp/efs-q1-run-$TAG
mkdir -p $A $D /tmp/efs-q1-tmp; cd $TREE
export TMPDIR=/tmp/efs-q1-tmp EFS_FUSE_PREFIX=${EFS_FUSE_PREFIX:-/data1/efs/deps/libfuse}
export EFS_QUERY_STAGE_TRACE=1 EFS_D3_QLOG=$A/qlog.txt
{ date -u +%FT%TZ; uptime; pgrep -u $USER -fl 'make_test_summary|sanitizer_check|qualify.py|ior' | grep -v pgrep || echo no-other; } > $A/start.txt
python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-3 --candidate 86a61fa18 \
  --work $D/w --out $D/o --port-base ${PB:-21540} --private-port-base ${PPB:-21500} --gates identity,d3-efs-load > $A/driver.log 2>&1
echo $? > $A/rc
{ date -u +%FT%TZ; uptime; } > $A/end.txt
cp -a $D/o $A/out 2>/dev/null; # the driver's own copy of the member logs is $A/out/loopback/efsd-n*.log
echo done > $A/finished
