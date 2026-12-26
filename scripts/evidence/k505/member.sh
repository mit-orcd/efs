#!/bin/bash
# K505 count: one efsd on a storage host. member.sh start TREE SLOTS PORT SEED|- | stop PORT
# SLOTS: space separated data slots; stores /data1/NN/k505-PORT/store, kept at stop (this run owns them).
set -euo pipefail
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2
case $1 in
start)
    tree=$2 slots=$3 port=$4 seed=$5
    ip=$(ip -4 -o addr show ibs1f0 | awk '{sub("/.*","",$4); print $4}')
    stores=
    for s in $slots; do
        d=/data1/$s/k505-$port
        mountpoint -q /data1/$s && [ -w /data1/$s ] && [ ! -e "$d" ] || { echo "slot /data1/$s unmounted, unwritable or $d exists" >&2; exit 1; }
        mkdir "$d" "$d/store"
        stores=$stores${stores:+,}$d/store
    done
    log=/tmp/efs/logs/k505
    mkdir -p $log
    if [ "$seed" = - ]; then # founding writes the store and exits; the server then starts plainly
        "$tree/efsd" --init-cluster "$ip:$port" "$stores" >$log/init-$port.log 2>&1; args="$ip:$port"
    else
        args="--join $seed --listen $ip:$port"
    fi
    nohup "$tree/efsd" $args "$stores" --quota 60G --discovery-port 0 >$log/efsd-$port.log 2>&1 </dev/null &
    echo $! >$log/efsd-$port.pid
    sleep 2
    kill -0 "$(cat $log/efsd-$port.pid)"
    echo "$ip:$port"
    ;;
stop)
    p=$(cat /tmp/efs/logs/k505/efsd-$2.pid)
    if grep -q k505 /proc/$p/cmdline 2>/dev/null; then
        kill $p
        for _ in $(seq 300); do kill -0 $p 2>/dev/null || break; sleep 0.1; done
    fi
    ! grep -q k505 /proc/$p/cmdline 2>/dev/null || { echo "efsd $p still running" >&2; exit 1; }
    ;;
esac
