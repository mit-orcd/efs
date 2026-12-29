#!/bin/bash
# one K401 member. ra4-member.sh start MY_IP SEED_IP | stop. Binaries from the shared scratch, store on this host's drive.
set -eu
B=~/orcd/scratch/efs/k423-ra4/bin; D=/data1/05/k423-ra4
case $1 in
start)
  mkdir $D; mkdir $D/store
  export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2
  if [ $2 = $3 ]; then $B/efsd --init-cluster $2:19790 $D/store > $D/init.log 2>&1; args=$2:19790; else args="--join $3:19790 --listen $2:19790"; fi
  nohup $B/efsd $args $D/store --quota 60G --discovery-port 0 > $D/efsd.log 2>&1 < /dev/null &
  echo $! > $D/pid; sleep 2; kill -0 $(cat $D/pid); echo started $(cat $D/pid) ;;
stop)
  p=$(cat $D/pid); [ "$(readlink /proc/$p/exe)" = "$(readlink -f $B/efsd)" ] || { echo "pid $p is not my efsd"; exit 0; }
  kill $p; for _ in $(seq 300); do kill -0 $p 2>/dev/null || break; sleep 0.1; done; kill -0 $p 2>/dev/null && echo STILL RUNNING || echo stopped ;;
esac
