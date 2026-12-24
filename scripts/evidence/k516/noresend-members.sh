# members-a.sh ARM TAG: three members (tree ARM-m) on this host, member 2's drive 0 slowed 200 ms; runs until
# $R/stop-TAG. A sampler writes member 2's sockets to $R/TAG.samples.
set -u
R=$HOME/orcd/scratch/efs/9f247620a-k516a; arm=$1; tag=$2; ip=10.1.223.63; seed=$ip:19660; echo $seed >$R/seed
W=/tmp/efs/logs/k505c/$tag; mkdir -p $W; rm -f $R/stop-$tag
pids=()
for j in 1 2 3; do
    stores=
    for s in 01 02 03 04; do mountpoint -q /data1/$s || exit 1; mkdir -p /data1/$s/$tag/s$j/store; stores=$stores${stores:+,}/data1/$s/$tag/s$j/store; done
    port=$((19660 + j - 1))
    if [ $j = 1 ]; then a="$ip:$port"; $R/$arm-m/tests/faults/efsd --init-cluster $ip:$port $stores >$W/init.log 2>&1 || exit 1; else a="--join $seed --listen $ip:$port"; fi
    us=0; [ $j = 2 ] && us=200000
    K516_SLOW_US=$us EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2 EFS_PUT_TICKET_DBG=1 \
        nohup $R/$arm-m/tests/faults/efsd $a $stores --quota 60G --discovery-port 0 >$W/efsd-$j.log 2>&1 </dev/null &
    pids+=($!); sleep 2; kill -0 $! || exit 1
done
echo started
while [ ! -e $R/stop-$tag ]; do
    pid=${pids[1]}
    echo "$(date -u +%H:%M:%S) $(ss -Htan "sport = :19661" | awk '{split($5,a,":"); c[$1" "a[1]]++} END {for (k in c) printf "%s=%d; ", k, c[k]}')"
    sleep 1
done >$R/$tag.samples
for p in "${pids[@]}"; do kill $p; done
for p in "${pids[@]}"; do while kill -0 $p 2>/dev/null; do sleep 1; done; done
echo stopped
