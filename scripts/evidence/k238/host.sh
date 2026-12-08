#!/bin/bash
# K238: the part of run.sh that runs on one ORCD host (script on stdin). start | mount | stop
set -euo pipefail
cmd=$1
W=$HOME/efs-k238
D=/data1/02/efs-k238-$USER            # local XFS: stores, logs, traces
M=/tmp/efs-k238-mnt-$USER
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2
ip=$(ip -4 -o addr show ibs1f0 | awk '{sub("/.*","",$4); print $4}')
case $cmd in
start)
    build=$2 label=$3 n=$4 seed=$5
    mkdir -p $D $W/out/$label
    [ ! -e $D/store ] || { echo "stale store $D/store" >&2; exit 1; }
    mkdir $D/store
    : > $D/trace
    if [ $seed = - ]; then args="$ip:19600 $D/store"; else args="--join $seed --listen $ip:19600 $D/store"; fi
    K238_TRACE=$D/trace nohup $W/$build/efsd $args --quota 40G > $D/efsd.log 2>&1 < /dev/null &
    echo $! > $D/pid
    for _ in $(seq 300); do grep -q 'efsd: listening\|raft-host: up\|Listening' $D/efsd.log && break; kill -0 $(cat $D/pid); sleep 0.1; done
    echo $ip:19600
    ;;
mount)
    build=$2 label=$3 seed=$4 place=$5
    out=$W/out/$label
    mgmt=$W/$build/efs-mgmt
    $mgmt raft-mkfs $seed > $out/mkfs.log 2>&1
    leaders() { $mgmt status $seed 2>/dev/null | sed -n 's/^ *node \([0-9]*\): leads \(.*\)$/\1 \2/p' | tr '\n' ';'; }
    leader_of() { $mgmt status $seed 2>/dev/null | sed -n "s/^ *node \([0-9]*\): leads .*group $1 (term.*/\1/p"; }
    ep_of() { $mgmt status $seed 2>/dev/null > $out/status.txt || true; python3 $W/ep.py $out/status.txt $1; }
    for _ in $(seq 300); do $mgmt status $seed 2>/dev/null | grep -q 'leaders: 2/2 groups.*4/4 members' && break; sleep 0.2; done
    if [ $place = both ]; then want="0:2 2:2"; else want="0:1 2:3"; fi
    for gt in $want; do
        g=${gt%:*} t=${gt#*:}
        for _ in $(seq 100); do
            l=$(leader_of $g)
            [ "$l" = $t ] && break
            [ -n "$l" ] && $mgmt raft-step-down $(ep_of $l) $g $t >> $out/stepdown.log 2>&1 || true
            sleep 0.3
        done
        [ "$(leader_of $g)" = $t ]
    done
    mkdir -p $M
    : > /dev/shm/efs-k238-trace
    K238_TRACE=/dev/shm/efs-k238-trace nohup $W/$build/efs-fuse $seed $M -f > $out/fuse.log 2>&1 < /dev/null &
    echo $! > /dev/shm/efs-k238-pid
    for _ in $(seq 300); do mountpoint -q $M && break; kill -0 $(cat /dev/shm/efs-k238-pid); sleep 0.1; done
    before=$(leaders)
    python3 $W/workload.py $M/stream /dev/shm/efs-k238-trace > $out/result.json
    after=$(leaders)
    echo "{\"label\":\"$label\",\"build\":\"$build\",\"place\":\"$place\",\"mount_member\":\"$seed\",\"before\":\"$before\",\"after\":\"$after\"}" > $out/placement.json
    cat $out/placement.json $out/result.json
    ;;
stop)
    label=${2:-}
    if [ -s /dev/shm/efs-k238-pid ]; then
        mountpoint -q $M && fusermount3 -u $M || true
        p=$(cat /dev/shm/efs-k238-pid)
        for _ in $(seq 200); do kill -0 $p 2>/dev/null || break; sleep 0.1; done
        ! kill -0 $p 2>/dev/null || { grep -q efs-fuse /proc/$p/cmdline && kill $p; }
        [ -z "$label" ] || cp /dev/shm/efs-k238-trace $W/out/$label/client.trace
        rm -f /dev/shm/efs-k238-pid /dev/shm/efs-k238-trace
        rmdir $M
    fi
    if [ -s $D/pid ]; then
        p=$(cat $D/pid)
        if grep -q efsd /proc/$p/cmdline 2>/dev/null; then
            kill $p
            for _ in $(seq 300); do kill -0 $p 2>/dev/null || break; sleep 0.1; done
        fi
        ! kill -0 $p 2>/dev/null || { echo "efsd $p still running" >&2; exit 1; }
        if [ -n "$label" ]; then
            cp $D/trace $W/out/$label/$(hostname -s).trace
            grep -c . $D/efsd.log > /dev/null && cp $D/efsd.log $W/out/$label/$(hostname -s).efsd.log
        fi
        ~/bin/edelete --force --delete $D/store > /dev/null
        rm -f $D/pid $D/trace $D/efsd.log
    fi
    ;;
esac
