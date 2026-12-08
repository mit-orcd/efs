#!/bin/bash
# One host's side of the private cluster. Run from the Mac, e.g.
#   orcd <host> 'bash ~/efs-fsc/scripts/host.sh member n1 IP:PORT /data1/01 /data1/02 ...'
# Layout: $B/src (unchanged alpha-1.1 build), $B/probe (probed build), $B/scripts.
# Env: SEED=IP:PORT joins that member; BUILD=src runs the unprobed build. Local logs and pids: /tmp/efs-fsc.
set -eu
B=$HOME/efs-fsc
L=/tmp/efs-fsc
mkdir -p $L
P=$B/${BUILD:-probe}   # BUILD=src: the unprobed alpha-1.1 build, for the overhead control
export LD_LIBRARY_PATH=$P/deps/libfuse/lib
cmd=$1; shift
case $cmd in
member)  # <name> <ip:port> <drive>...
    name=$1 ep=$2; shift 2
    roots=
    for d in "$@"; do mkdir -p $d/efs-fsc/$name; roots=$roots,$d/efs-fsc/$name; done
    gcc -O2 -shared -fPIC -o $L/syncshim.so $B/scripts/syncshim.c -ldl
    if [ -n "${SEED:-}" ]; then set -- --join $SEED --listen $ep; else set -- $ep; fi
    SYNCSHIM_LOG=$L/$name.sync LD_PRELOAD=$L/syncshim.so \
        nohup $P/efsd "$@" ${roots#,} --quota 100G --discovery-port 0 \
        >$L/$name.log 2>&1 </dev/null &
    echo $! >$L/$name.pid
    ;;
mount)   # <ip:port>
    mkdir -p $L/mnt
    nohup $P/efs-fuse $1 $L/mnt -f >$L/fuse${BUILD:+-$BUILD}.log 2>&1 </dev/null &
    echo $! >$L/fuse.pid
    for _ in $(seq 100); do mountpoint -q $L/mnt && break; python3 -c 'import time; time.sleep(0.1)'; done
    mountpoint $L/mnt
    ;;
row)     # <name> <threads> <own|one> <KiB> <fsyncs per thread>
    strace -f --seccomp-bpf -ttt -T -y -e trace=fsync -o $L/$1.strace \
        python3 $B/scripts/workload.py $L/mnt "$2" "$3" "$4" "$5" $L/$1.json
    ;;
stream)  # 1 GiB buffered dd with one final fsync()
    [ -f /dev/shm/efs-fsc.src ] || dd if=/dev/urandom of=/dev/shm/efs-fsc.src bs=1M count=1024 status=none
    t0=$(date +%s.%N)
    strace -f --seccomp-bpf -ttt -T -e trace=fsync -o $L/stream.strace \
        dd if=/dev/shm/efs-fsc.src of=$L/mnt/stream.$$ bs=1M count=1024 conv=fsync status=none
    t1=$(date +%s.%N)
    echo "{\"t0\": $t0, \"t1\": $t1}" >$L/stream.json
    cat $L/stream.json
    rm -f /dev/shm/efs-fsc.src
    ;;
stop)    # unmount, then stop this host's processes by recorded pid
    if mountpoint -q $L/mnt; then fusermount3 -u $L/mnt; fi
    for f in $L/*.pid; do
        [ -f $f ] || continue
        p=$(cat $f)
        if grep -qa efs-fsc /proc/$p/cmdline 2>/dev/null; then
            kill $p; timeout 60 tail --pid=$p -f /dev/null || echo "still running: $p"
        fi
    done
    ;;
esac
