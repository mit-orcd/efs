#!/bin/bash
# fcstor003, held alone: K401 rand-r32 and shuffle, base 053dd76e95bb against head cb4d55c2d3, three members on this host.
set -euo pipefail
D=/data1/06/k423-ra
export TMPDIR=$D/tmp EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2
mkdir -p $D/tmp $D/logs
for x in base:053dd76e95bb head:cb4d55c2d3 old:1c75aecb18; do
  n=${x%:*}; [ ! -x $D/$n/efs-fuse ] || { echo "$n kept $(sha256sum $D/$n/efs-fuse | cut -c1-16)"; continue; }
  mkdir $D/$n
  git -C ~/orcd/scratch/efs/efs-src.git archive ${x#*:} | tar -x -C $D/$n
  (cd $D/$n && EFS_GIT_ID=$n-k423 nice make -j8 all > $D/logs/$n-build.log 2>&1)
  echo "$n built $(sha256sum $D/$n/efs-fuse | cut -c1-16) efsd $(sha256sum $D/$n/efsd | cut -c1-16)"
done
ip=172.16.223.57 pids=()
stop() { for p in "${pids[@]}"; do kill $p 2>/dev/null || true; done; for p in "${pids[@]}"; do for _ in $(seq 300); do kill -0 $p 2>/dev/null || break; sleep 0.1; done; kill -0 $p 2>/dev/null && echo "efsd $p STILL RUNNING" || true; done; }
trap stop EXIT
for i in 1 2 3; do
  port=$((19789 + i)); mkdir -p $D/store2/m$i-a $D/store2/m$i-b
  if [ $i = 1 ]; then # founding writes the store and exits; the server then starts plainly
    $D/base/efsd --init-cluster $ip:$port $D/store2/m$i-a,$D/store2/m$i-b > $D/logs/init2.log 2>&1; args="$ip:$port"; else args="--join $ip:19790 --listen $ip:$port"; fi
  $D/base/efsd $args $D/store2/m$i-a,$D/store2/m$i-b --quota 60G --discovery-port 0 > $D/logs/efsd2-$i.log 2>&1 < /dev/null &
  pids+=($!); sleep 2; kill -0 $!
done
MEMBERS="$ip:19790 $ip:19791 $ip:19792" MROOT=/tmp/efs/mounts/k423-ra RUN=mnt LOGDIR=$D/logs \
  ONLY="rand-r32-128k shuf-r1-128k" $D/head/scripts/evidence/k401/gate.sh $D/round2 10 15 devel=$D/base k401=$D/head
python3 $D/head/scripts/evidence/k401/round_sum.py $D/round2/runs.jsonl
# the K401 head that lost 57% on streams5-1fd (and 36% on stride-12) against devel, against the fixed head; same cluster and file
MEMBERS="$ip:19790 $ip:19791 $ip:19792" MROOT=/tmp/efs/mounts/k423-ra RUN=mnt LOGDIR=$D/logs KEEP=1 \
  ONLY="stride-12 streams5-1fd" $D/head/scripts/evidence/k401/gate.sh $D/round3 10 15 old=$D/old head=$D/head
echo ROUND3-DONE
