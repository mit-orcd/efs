#!/bin/bash
# One efsd on a storage host. member.sh start TREE SLOT PORT SEED|- OBS(0|1) | stop PORT
# Store /data1/SLOT/creates48-PORT/store, new at each start (this run owns it); log on the host's /tmp.
set -euo pipefail
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2
log=/tmp/efs/logs/creates48
case $1 in
start)
    tree=$2 slot=$3 port=$4 seed=$5 obs=$6
    ip=$(ip -4 -o addr show ibs1f0 | awk '{sub("/.*","",$4); print $4}')
    [ -n "$ip" ] || { echo "no address on ibs1f0" >&2; exit 1; }
    d=/data1/$slot/creates48-$port
    mountpoint -q /data1/$slot && [ -w /data1/$slot ] && [ ! -e "$d" ] || { echo "slot /data1/$slot unmounted, unwritable or $d exists" >&2; exit 1; }
    mkdir "$d" "$d/store"
    mkdir -p $log
    if [ "$seed" = - ]; then # --init-cluster only founds and exits; the server is then started without it
        EFS_STORE_ROOT=$d "$tree/efsd" --init-cluster "$ip:$port" "$d/store" >$log/init-$port.log 2>&1
        args="$ip:$port"
    else args="--join $seed --listen $ip:$port"; fi
    [ "$obs" = 1 ] && export EFS_BATCH_OBS=1
    EFS_STORE_ROOT=$d nohup "$tree/efsd" $args "$d/store" --quota 20G --discovery-port 0 >$log/efsd-$port.log 2>&1 </dev/null &
    echo $! >$log/efsd-$port.pid
    sleep 2
    kill -0 "$(cat $log/efsd-$port.pid)"
    echo "$ip:$port"
    ;;
stop)
    p=$(cat $log/efsd-$2.pid)
    if grep -q creates48 /proc/$p/cmdline 2>/dev/null; then
        kill $p
        for _ in $(seq 300); do kill -0 $p 2>/dev/null || break; sleep 0.1; done
    fi
    ! grep -q creates48 /proc/$p/cmdline 2>/dev/null || { echo "efsd $p still running" >&2; exit 1; }
    ;;
esac
