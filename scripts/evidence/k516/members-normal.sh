# members-normal.sh: three members on this host, member 2 drive 0 slowed until $R/normal-e exists; runs until $R/stop-members
set -u
R=$HOME/orcd/scratch/efs/090704361582-k516
NORMAL=$R/normal-e
ip=10.1.223.63; seed=$ip:19660; echo $seed > $R/seed-e
W=/tmp/efs/logs/k505c/k516e; mkdir -p $W; rm -f $NORMAL
pids=()
for j in 1 2 3; do
    stores=
    for s in 01 02 03 04; do mountpoint -q /data1/$s || exit 1; mkdir -p /data1/$s/k516e/s$j/store; stores=$stores${stores:+,}/data1/$s/k516e/s$j/store; done
    port=$((19660 + j - 1))
    if [ $j = 1 ]; then a="$ip:$port"; else a="--join $seed --listen $ip:$port"; fi
    us=0; [ $j = 2 ] && us=200000
    K516_SLOW_US=$us K516_NORMAL=$NORMAL EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2 EFS_PUT_TICKET_DBG=1 \
        nohup $R/tree2/tests/faults/efsd $a $stores --quota 60G --discovery-port 0 >$W/efsd-$j.log 2>&1 </dev/null &
    pids+=($!); sleep 2; kill -0 $! || exit 1
done
echo started
while [ ! -e $R/stop-members ]; do sleep 2; done
for p in "${pids[@]}"; do kill $p; done
for p in "${pids[@]}"; do while kill -0 $p 2>/dev/null; do sleep 1; done; done
echo stopped
