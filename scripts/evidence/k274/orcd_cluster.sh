#!/bin/bash
# K274 gate, cases 6 and 7 on two ORCD hosts (script on stdin of each host, via the orcd helper):
#   orcd_cluster.sh start ID SEED|-   one member; env W (tree dir holding head/), RUN (run dir name), IPDEV, DEV (mlx5_0)
#   orcd_cluster.sh stop              this host's members (by pid file, exe checked)
#   orcd_cluster.sh clean             remove /data1/efs/runs/$RUN on this host and $T
# Members use the head efsd for both sides of a timing pair. Port 23700+ID; stores /data1/efs/runs/$RUN/nID.
set -euo pipefail
W=${W:?} RUN=${RUN:?} T=${T:-/tmp/$RUN} DEV=${DEV:-mlx5_0}
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=$DEV
case $1 in
start)
    id=$2 seed=$3
    mkdir -p $T /data1/efs/runs/$RUN/n$id
    ip=$(ip -4 -o addr show $IPDEV | awk '{sub("/.*","",$4); print $4}'); port=$((23700 + id))
    [ -z "$(ss -ltnH "sport = :$port")" ] || { echo "port $port busy"; exit 1; }
    store=/data1/efs/runs/$RUN/n$id
    if [ $seed = - ]; then args="$ip:$port"; else args="--join $seed --listen $ip:$port"; fi
    nohup $W/head/efsd $args $store --quota ${QUOTA:-40G} --discovery-port 0 > $T/efsd$id.log 2>&1 < /dev/null &
    echo $! > $T/efsd$id.pid; kill -0 $!; echo "$ip:$port" ;;
stop)
    for f in $T/efsd*.pid; do
        [ -s $f ] || continue
        p=$(cat $f)
        case "$(readlink /proc/$p/exe || true)" in */efsd) kill $p; while [ -e /proc/$p/exe ]; do sleep 0.2; done ;; esac
        rm -f $f
    done ;;
clean) rm -rf /data1/efs/runs/$RUN $T ;;
esac
