#!/bin/bash
# K531 own copy of the owner's members.sh (k473g-1223): one cluster per build, two stores per member.
# members-own.sh start|stop ARM   ARM = plain (f0aa06f2bd) or prn (9d13d44231). Run dirs k531-10-r4<ARM>, stores in /data1/NN/<dir>/store.
set -uo pipefail
ARM=$2
case $ARM in
plain) T=$HOME/orcd/scratch/efs/k531-own/plain; PORT=19741; D=k531-10-r4plain; pairs="02,03 04,05 06,07";;
prn)   T=$HOME/orcd/scratch/efs/k531-own/prn;   PORT=19751; D=k531-10-r4prn;   pairs="08,09 10,11 12,13";;
one)  T=$HOME/orcd/scratch/efs/k531-own/one;   PORT=19761; D=k531-10-r5one;  pairs="08,09 10,11 12,13";;
*) echo "bad arm"; exit 2;;
esac
R=$HOME/orcd/scratch/efs/k531-own/run-$ARM; ip=172.16.223.63; seed=$ip:$PORT
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2 LD_LIBRARY_PATH=$HOME/efs/libfuse/3.18.3/lib
mkdir -p $R
case $1 in
start)
  i=0
  for pr in $pairs; do
    port=$((PORT + i)); stores=""
    for s in ${pr//,/ }; do
      d=/data1/$s/$D
      mountpoint -q /data1/$s && [ ! -e $d ] || { echo "slot $s unmounted or $d exists" >&2; exit 1; }
      mkdir $d $d/store || exit 1; stores=$stores${stores:+,}$d/store
    done
    if [ $i = 0 ] && [ $ARM = one ]; then args="$ip:$port"; elif [ $i = 0 ]; then $T/efsd --init-cluster $ip:$port $stores --quota 60G --discovery-port 0 > $R/init.log 2>&1 < /dev/null; echo "INIT rc=$?"; args="$ip:$port"; else args="--join $seed --listen $ip:$port"; fi
    nohup $T/efsd $args $stores --quota 60G --discovery-port 0 > $R/efsd$i.log 2>&1 < /dev/null &
    echo $! > $R/efsd$i.pid
    sleep 2; kill -0 $! || { echo "member $i died"; tail -5 $R/efsd$i.log; exit 1; }
    i=$((i+1))
  done
  sleep 3; $T/efs-mgmt raft-mkfs $seed > $R/mkfs.txt 2>&1; echo "MKFS rc=$?"
  ;;
stop)
  for i in 0 1 2; do
    p=$(cat $R/efsd$i.pid 2>/dev/null) || continue
    grep -q efsd /proc/$p/cmdline 2>/dev/null && kill $p
    for _ in $(seq 300); do kill -0 $p 2>/dev/null || break; sleep 0.1; done
    ! kill -0 $p 2>/dev/null || { echo "member $i pid $p still running"; exit 1; }
  done
  echo STOPPED
  ;;
esac
