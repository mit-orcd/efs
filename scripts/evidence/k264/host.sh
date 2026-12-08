#!/bin/bash
# K264/K265: one host's part, script on stdin: host.sh start N SEED|- | stop    (members)
#   build            (client: both trees, from $W/{base,head}.tar and a built libfuse prefix $FUSE)
# W: shared-home work directory (fcstor does not mount /orcd/scratch). Stores: six data slots, /data1/{02..07}/k264-$USER.
set -euo pipefail
W=$HOME/efs-k264
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2
PID=/tmp/k264-$USER.pid
SLOTS="02 03 04 05 06 07"
case $1 in
build)
    for t in base head probe; do
        src=$t; [ $t != probe ] || src=head
        mkdir -p $W/$t/deps && tar -x -C $W/$t -f $W/$src.tar
        [ $t != probe ] || python3 $W/probe.py $W/$t
        cp -a $FUSE $W/$t/deps/libfuse
        sed -i "s|^prefix=.*|prefix=$W/$t/deps/libfuse|" $W/$t/deps/libfuse/lib*/pkgconfig/fuse3.pc
        make -s -j24 -C $W/$t all efsd > $W/$t.build.log 2>&1
        sha256sum $W/$t/efs-fuse $W/$t/efsd
    done
    cc -O2 -Wall -Wextra -Werror -pthread $W/head/scripts/evidence/read-scaling/reader.c -o $W/reader
    ;;
start)
    ip=$(ip -4 -o addr show ibs1f0 | awk '{sub("/.*","",$4); print $4}')
    stores=
    for s in $SLOTS; do
        d=/data1/$s/k264-$USER
        mountpoint -q /data1/$s && [ ! -e $d ] || { echo "slot $s unmounted or $d exists" >&2; exit 1; }
        mkdir $d $d/store
        stores=$stores${stores:+,}$d/store
    done
    if [ $3 = - ]; then args="$ip:19640"; else args="--join $3 --listen $ip:19640"; fi
    nohup $W/head/efsd $args $stores --quota 60G --discovery-port 0 > /tmp/k264-$USER.efsd.log 2>&1 < /dev/null &
    echo $! > $PID
    sleep 2; kill -0 $(cat $PID)
    echo $ip:19640
    ;;
stop)
    if [ -s $PID ]; then
        p=$(cat $PID)
        if grep -q k264 /proc/$p/cmdline 2>/dev/null; then
            kill $p
            for _ in $(seq 300); do kill -0 $p 2>/dev/null || break; sleep 0.1; done
        fi
        ! kill -0 $p 2>/dev/null || { echo "efsd $p still running" >&2; exit 1; }
        for s in $SLOTS; do
            [ ! -d /data1/$s/k264-$USER ] || ~/bin/edelete --force --delete /data1/$s/k264-$USER > /dev/null
        done
        rm -f $PID /tmp/k264-$USER.efsd.log
    fi
    ;;
esac
