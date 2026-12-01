#!/bin/bash
# k106-fcstor013-all.sh first|rest: one stage at a time on the branch (/tmp/efs-k106-b2) and devel (/tmp/efs-k106-dev).
# first: both builds, unit tests and mutants, a short smoke of every new driver. rest: make test and sanitizers, the
# live tests the ruling names, the forced runs, the 13-mount measurement.
B=/tmp/efs-k106-b2 V=/tmp/efs-k106-dev H=$HOME
stage() { local n=$1; shift; echo "STAGE $n start $(date -u +%T)"; "$@" > $B/stage-$n.log 2>&1; echo "STAGE $n rc=$? $(date -u +%T)"; }
if [ $1 = first ]; then
  stage build bash $H/k106-fcstor013-b.sh $B
  grep -q BUILD-DONE $B/stage-build.log || exit 1
  stage build-dev bash $H/k106-fcstor013-b.sh $V
  # the drivers the devel runs share with the branch
  for f in scripts/evidence/k106/mounts13.py scripts/evidence/k205b/live_over.py scripts/evidence/task-gg/healthy_load.py; do
    mkdir -p $V/tree/$(dirname $f); cp $B/tree/$f $V/tree/$f; done
  stage units bash $H/k106-fcstor013-unit2.sh $B
  stage smoke bash $H/k106-fcstor013-live.sh $B smoke smoke
  stage smoke-m13 bash $H/k106-fcstor013-m13.sh $B 20
else
  stage maketest bash $H/k106-fcstor013-net.sh $B maketest
  stage san bash $H/k106-fcstor013-net.sh $B san
  for g in false-cut k34k35 load stop halt inflight sites; do stage $g bash $H/k106-fcstor013-live.sh $B live $g; done
  stage stop-dev bash $H/k106-fcstor013-live.sh $V live stop
  stage forced bash $H/k106-fcstor013-forced.sh $B forced
  stage mounts13 bash $H/k106-fcstor013-m13.sh $B
  stage mounts13-dev bash $H/k106-fcstor013-m13.sh $V
fi
echo "ALL-$1-DONE"
