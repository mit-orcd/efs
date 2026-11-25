#!/bin/bash
# usage: CAND=<full commit id> [TRACE=1] [TREE=dir] [PB=port] [PPB=port] [TOPO=loopback-3] run_d3.sh TAG
# On a test host, in screen. TREE (default /tmp/efs-q1-tree) is built with EFS_GIT_ID=$CAND; raw output goes to ~/efs-artifacts/q1-20261124/TAG.
# [LEAK=N] injects N never-closed first pages (EFS_D3_LEAK). Runs only the d3-efs-load gate on TOPO (default loopback-3) with the per-query log (EFS_D3_QLOG).
set -u
TAG=$1; TREE=${TREE:-/tmp/efs-q1-tree}; A=~/efs-artifacts/q1-20261124/$TAG; D=/tmp/efs-q1-run-$TAG
mkdir -p $A $D /tmp/efs-q1-tmp; cd $TREE
export TMPDIR=/tmp/efs-q1-tmp EFS_FUSE_PREFIX=${EFS_FUSE_PREFIX:-/data1/efs/deps/libfuse}
export EFS_D3_LEAK=${LEAK:-0} EFS_QUERY_STAGE_TRACE=${TRACE:-0} EFS_D3_QLOG=$A/qlog.txt   # TRACE=1: server stage lines in the member logs
{ date -u +%FT%TZ; uptime; pgrep -u $USER -fl 'make_test_summary|sanitizer_check|qualify.py|ior' | grep -v pgrep || echo no-other; } > $A/start.txt
python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology ${TOPO:-loopback-3} --candidate ${CAND:?CAND=<full commit id>} \
  --work $D/w --out $D/o --port-base ${PB:-21540} --private-port-base ${PPB:-21500} --gates identity,d3-efs-load > $A/driver.log 2>&1
echo $? > $A/rc
{ date -u +%FT%TZ; uptime; } > $A/end.txt
cp -a $D/o $A/out 2>/dev/null; # the driver's own copy of the member logs is $A/out/loopback/efsd-n*.log
echo done > $A/finished
