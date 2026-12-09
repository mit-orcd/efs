#!/bin/bash
# K264: base against head efs-fuse over one running cluster and one fixture, on the client host.
#   client.sh SEED fill             mkfs, one 10 GiB file and eight 1 GiB files
#   client.sh SEED run [ROUNDS]     alternated rounds, a fresh mount per case; one line per case
#   client.sh SEED sum TREE         whole-file sha256 through a fresh mount
#   client.sh SEED whatif           K265: probe, oneq and front trees, each with the 256 MiB default and 1 GiB buffer
#   client.sh SEED probe            K265: the probe tree at 1, 8, 32 aligned and 32 rotated readers, three runs
set -euo pipefail
W=$HOME/efs-k264
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2
SEED=$1
M=/tmp/k264-$USER/mnt
MEMBERS=${MEMBERS:?space separated ip:port of the four members}
mnt() {
    mkdir -p $M
    $W/$1/efs-fuse $SEED $M -f > /tmp/k264-$USER/fuse.log 2>&1 < /dev/null &
    FUSE_PID=$!
    for _ in $(seq 300); do mountpoint -q $M && return; kill -0 $FUSE_PID; sleep 0.1; done
    return 1
}
unmnt() { fusermount3 -u $M; wait $FUSE_PID; }
disk_read() { for m in $MEMBERS; do $W/head/efs-mgmt io-stats $m; done | awk '$1=="disk_read"{split($3,a,"=");s+=a[2]}END{printf "%.0f\n",s}'; }
one() { # tree name rotate lanes files...
    local t=$1 name=$2 rot=$3 n=$4; shift 4
    mnt $t
    local b a j
    b=$(disk_read)
    j=$(env ${rot:+EFS_SCALE_ROTATE=1} timeout -k 10 100 $W/reader $n 1048576 "$@")
    a=$(disk_read)
    unmnt
    python3 -c 'import json,sys;j=json.loads(sys.argv[1]);print(sys.argv[2],sys.argv[3],"GiB/s=%.3f"%j["GiB_per_second"],"disk/app=%.3f"%((int(sys.argv[5])-int(sys.argv[4]))/j["bytes"]))' "$j" $t $name $b $a
}
case $2 in
fill)
    $W/head/efs-mgmt raft-mkfs $SEED
    mnt head
    dd if=/dev/urandom bs=1M count=10240 iflag=fullblock status=none | tee >(sha256sum > /tmp/k264-$USER/big.sha) |
        dd of=$M/big bs=1M iflag=fullblock conv=fsync status=none
    for i in 0 1 2 3 4 5 6 7; do dd if=/dev/urandom of=$M/f$i bs=1M count=1024 iflag=fullblock conv=fsync status=none; done
    ls -l $M; cat /tmp/k264-$USER/big.sha
    unmnt
    ;;
run)
    for r in $(seq ${3:-5}); do
        for t in $([ $((r % 2)) = 1 ] && echo base head || echo head base); do
            one $t one "" 1 $M/big
            one $t eight-files "" 8 $M/f{0..7}
            for n in 16 32; do
                one $t aligned$n "" $n $M/big
                one $t rotated$n 1 $n $M/big
            done
        done
    done
    ;;
probe)
    sched() { cat /proc/$FUSE_PID/task/*/schedstat 2>/dev/null | awk '{r+=$1;w+=$2}END{printf "%.0f %.0f\n",r,w}' || true; } # a thread may exit while listed
    mkdir -p $W/rec
    for r in 1 2 3; do
        for c in "1 " "8 " "32 " "32 1"; do
            read n rot <<< "$c"
            name=n$n${rot:+rot}.$r
            K265_OUT=$W/rec/$name mnt probe
            b=$(sched)
            j=$(env ${rot:+EFS_SCALE_ROTATE=1} timeout -k 10 100 $W/reader $n 1048576 $M/big)
            a=$(sched)
            unmnt
            echo "== $name $j"
            echo "$b $a" | awk '{printf "efs-fuse threads: on cpu %.2f s, runnable but waiting %.2f s\n",($3-$1)/1e9,($4-$2)/1e9}'
            python3 $W/reduce.py $W/rec/$name
            rm -f $W/rec/$name
        done
    done
    rmdir $W/rec
    ;;
whatif)
    for r in 1 2 3; do
        for tree in probe oneq front; do
            for hard in 268435456 1073741824; do
                for n in 1 8 32; do
                    export EFS_DCACHE_HARD_BYTES=$hard K265_OUT=/tmp/k264-$USER/rec
                    line=$(one $tree n$n "" $n $M/big)
                    echo "$line hard=$((hard >> 20))MiB $(python3 $W/reduce.py $K265_OUT | awk '/batch entry->last done/{split($0,a,"p50=");printf "batch_p50_us=%.0f",a[2]}')"
                    rm -f $K265_OUT
                done
            done
        done
    done
    ;;
sum)
    mnt $3
    cat /tmp/k264-$USER/big.sha
    dd if=$M/big bs=1M iflag=fullblock status=none | sha256sum
    unmnt
    ;;
esac
