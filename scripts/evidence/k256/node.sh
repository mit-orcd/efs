#!/bin/bash
# K256, on one member host: node.sh start <tag> <1|2|3> <ip of member 1> <my ip> | node.sh stop <tag> <1|2|3>
# Tree in ~/build/k256/src (shared home), logs in ~/build/k256/run/<tag>, store in /data1/02/k256/<tag>.
set -e
B=$HOME/build/k256; R=$B/run/$2; S=/data1/02/k256/$2; PORT=23456
if [ "$1" = start ]; then
  mkdir -p $R $S/n$3
  ARGS="$S/n$3 --quota 4G --writers 2 --discovery-port 0"
  if [ $3 = 1 ]; then ARGS="$4:$PORT $ARGS"; else
    for i in $(seq 300); do grep -q 'raft-host: up ' $R/n1.log && break; sleep 0.1; done
    ARGS="--join $4:$PORT --listen $5:$PORT $ARGS"
  fi
  # K256_TREE=probe runs the probe build; K256_ENV adds its variables (LD_PRELOAD, EFS_BATCH_OBS, KP_*)
  env EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_0 $K256_ENV nohup $B/${K256_TREE:-src}/tests/faults/efsd $ARGS > $R/n$3.log 2>&1 < /dev/null &
  echo $! > $S/n$3.pid
else
  P=$(cat $S/n$3.pid)
  # CPU seconds of the busiest threads since the member started
  for t in /proc/$P/task/*; do awk -v hz=$(getconf CLK_TCK) '{n=$2; sub(/.*\) /,""); print n, ($12+$13)/hz}' $t/stat; done | sort -k2 -rn | head -6 > $R/n$3.cpu
  kill -TERM $P
  timeout 60 tail --pid=$P -f /dev/null || { echo "n$3 pid $P did not stop"; exit 1; }
  $HOME/bin/edelete --force --delete $S > /dev/null
fi
