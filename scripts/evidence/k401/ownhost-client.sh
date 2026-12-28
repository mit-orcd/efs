#!/bin/bash
# fcstor006, held alone: K401 cells with the client on its own host. base = 1.0.1 H2 83754554ee21, head cb4d55c2d3,
# old 1c75aecb18. ra4-client.sh build | run IP8 IP9 IP11
set -euo pipefail
D=/data1/05/k423-ra4; S=~/orcd/scratch/efs/k423-ra4
if [ $1 = build ]; then
  mkdir $D $D/logs $D/tmp; mkdir -p $S/bin; export TMPDIR=$D/tmp
  for x in base:83754554ee21 head:cb4d55c2d3 old:1c75aecb18; do
    n=${x%:*}; mkdir $D/$n
    git -C ~/orcd/scratch/efs/efs-src.git archive ${x#*:} | tar -x -C $D/$n
    (cd $D/$n && EFS_GIT_ID=$n-k423 nice make -j16 efsd efs-fuse efs-mgmt > $D/logs/$n-build.log 2>&1)
    echo "$n built $(sha256sum $D/$n/efs-fuse | cut -c1-16) efsd $(sha256sum $D/$n/efsd | cut -c1-16)"
  done
  cp $D/base/efsd $S/bin/
  echo BUILT; exit
fi
export TMPDIR=$D/tmp EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2
M="$2:19790 $3:19790 $4:19790"
g() { MEMBERS="$M" MROOT=/tmp/efs/mounts/k423-ra4 RUN=mnt LOGDIR=$D/logs ONLY="$ONLY" $D/head/scripts/evidence/k401/gate.sh "$@"; }
ONLY="stride-12 streams5-1fd seq-r1-64k rand-r1-128k rand-r32-128k shuf-r1-128k" g $D/round 10 15 devel=$D/base k401=$D/head
python3 $D/head/scripts/evidence/k401/round_sum.py $D/round/runs.jsonl || true
ONLY="stride-12 streams5-1fd" KEEP=1 g $D/round-old 10 15 old=$D/old head=$D/head
echo ALL-DONE
