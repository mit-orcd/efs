#!/bin/bash
# One private efsd for the K473 cell, stores /data1/NN/$RUN/store-PORT (RUN, default k473-cell; QUOTA, default 20G) on the given slots.
#   k473_member.sh start EFSD PORT SEED|- SLOT...   (prints ip:port)
#   k473_member.sh stop PORT                        (stores are kept)
set -euo pipefail
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=${EFS_RDMA_DEV:-mlx5_2}
case $1 in
start)
    efsd=$2 port=$3 seed=$4; shift 4
    ip=$(ip -4 -o addr show ibs1f0 | awk '{sub("/.*","",$4); print $4}')
    stores= first=
    for n; do
        d=/data1/$n/${RUN:-k473-cell}
        mountpoint -q /data1/$n && [ -w /data1/$n ] && [ ! -e $d/store-$port ] || { echo "slot $n unmounted, unwritable or $d/store-$port exists" >&2; exit 1; }
        mkdir -p $d/store-$port
        stores=$stores${stores:+,}$d/store-$port; first=${first:-$d}
    done
    args=$ip:$port; [ $seed = - ] || args="--join $seed --listen $ip:$port"
    screen -L -Logfile $first/efsd-$port.log -dmS k473-$port $efsd $args $stores --quota ${QUOTA:-20G} --discovery-port 0
    sleep 3; screen -ls | grep -q "\.k473-$port\b"
    echo $ip:$port
    ;;
stop)
    screen -S k473-$2 -X stuff $'\003' || true
    for _ in $(seq 300); do screen -ls | grep -q "\.k473-$2\b" || exit 0; sleep 0.1; done
    echo "efsd on port $2 still running" >&2; exit 1
    ;;
esac
