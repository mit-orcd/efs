#!/bin/bash
# K265 landing speed check: devel against the branch, 32/16/8/1 readers. ORCD, fcstor.
#   landing.sh build DEVEL HEAD          (build host; trees already at $S/<commit>-k265s)
#     build on a host of the cluster CPU type (-march=native; an AVX-512 build dies with SIGILL on fcstor)
#   landing.sh start RUN DEVEL SEED|-    (on each member; six stores in slots 02..07, efsd in a screen)
#   landing.sh stop RUN                  (on each member; stops efsd, keeps the stores)
#   landing.sh client RUN DEVEL HEAD SEED "MEMBER..."   (client, in a screen)
set -euo pipefail
S=$HOME/orcd/scratch/efs
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=${RDEV:-mlx5_2}   # node9900: RDEV=mlx5_0 MROOT=/data1/efs/mounts
PORT=${PORT:-19640}
case $1 in
build)
    for c in $2 $3; do
        t=$S/$c-k265s
        make -C $t FUSE_ROOTS=$HOME/efs/libfuse -j32 all efsd > $t/build.log 2>&1
        flags=$(grep -m1 -E '^gcc .* src/client/read\.c$' $t/build.log | sed "s/ -DEFS_BUILD_TIME=[^ ]*//;s/ -c -o .*//")
        echo "commit=$c efs-fuse=$(sha256sum $t/efs-fuse | cut -c1-16) flags=$flags" | tee $t/build.id
    done
    cc -O2 -Wall -Wextra -pthread -o $S/$3-${SUF:-k265s}/lanes3 $S/$3-${SUF:-k265s}/scripts/evidence/k265/lanes3.c
    ;;
start)
    run=$2 D=$S/$3-${SUF:-k265s}
    ip=$(ip -4 -o addr show ibs1f0 | awk '{sub("/.*","",$4); print $4}')
    stores=
    for n in 02 03 04 05 06 07; do
        d=/data1/$n/$run
        mountpoint -q /data1/$n && [ -w /data1/$n ] && [ ! -e $d ] || { echo "slot $n unmounted, unwritable or $d exists" >&2; exit 1; }
        mkdir $d $d/store
        stores=$stores${stores:+,}$d/store
    done
    args="--join $4 --listen $ip:$PORT"
    if [ $4 = - ]; then  # founding exits; the server then starts plainly
        $D/efsd --init-cluster $ip:$PORT $stores >/data1/02/$run/init.log 2>&1; args=$ip:$PORT
    fi
    screen -L -Logfile /data1/02/$run/efsd.log -dmS $run $D/efsd $args $stores --quota 60G --discovery-port 0
    sleep 3; screen -ls | grep -q "\.$run\b"
    echo $ip:$PORT
    ;;
stop)
    screen -S $2 -X stuff $'\003' || true
    for _ in $(seq 300); do screen -ls | grep -q "\.$2\b" || exit 0; sleep 0.1; done
    echo "efsd of $2 still running" >&2; exit 1
    ;;
client)
    run=$2 D=$S/$3-${SUF:-k265s} H=$S/$4-${SUF:-k265s} SEED=$5 MEMBERS=$6
    OUT=$H/${OUTNAME:-speed}; M=${MROOT:-/tmp/efs/mounts}/$run; G16=$((16 << 30)); CLK=$(getconf CLK_TCK)
    mkdir -p $OUT $M
    findmnt -rn $M && { echo "$M already mounted" >&2; exit 1; }
    mnt() {
        $1/efs-fuse $SEED $M -f > $OUT/fuse.log 2>&1 < /dev/null & FUSE_PID=$!
        for _ in $(seq 300); do mountpoint -q $M && return 0; kill -0 $FUSE_PID; sleep 0.1; done
        return 1
    }
    unmnt() { fusermount3 -u $M; wait $FUSE_PID; }
    disk_read() { for m in $MEMBERS; do $D/efs-mgmt io-stats $m; done | awk '$1=="disk_read"{split($3,a,"=");s+=a[2]}END{printf "%.0f\n",s}'; }
    gets() { for m in $MEMBERS; do $D/efs-mgmt io-stats $m; done | awk '$1=="get_chunk"{split($2,a,"=");s+=a[2]}END{printf "%.0f\n",s}'; }
    ticks() { awk '{print $14+$15}' /proc/$FUSE_PID/stat; }
    $D/efs-mgmt raft-mkfs $SEED
    mnt $D
    $H/lanes3 fill $G16 $M/big  # a pattern lanes3 checks on every read
    unmnt
    all=($D $H); for c in ${MORE:-}; do all+=($S/$c-${SUF:-k265s}); done; n_t=${#all[@]}   # MORE="commit ..": more trees, in rotation
    for n in ${READERS:-32 16 8 1}; do for r in $(seq ${ROUNDS:-3}); do
        for k in $(seq 0 $((n_t - 1))); do
            t=${all[$(((k + r - 1) % n_t))]}
            mnt $t
            d0=$(disk_read); g0=$(gets); c0=$(ticks); t0=$(date +%s.%N)
            out=$($H/lanes3 $n $G16 15 $M/big)
            t1=$(date +%s.%N); c1=$(ticks); d1=$(disk_read); g1=$(gets)
            unmnt
            python3 -c '
import json,sys
j=json.loads(sys.argv[1]); d0,d1,c0,c1,clk,t1,t0=map(float,sys.argv[2:9]); g0,g1=map(float,sys.argv[12:14]); gib=j["bytes"]/2**30
print(json.dumps(dict(j, readers=int(sys.argv[9]), round=int(sys.argv[10]),
    cpu_s_per_GiB=round((c1-c0)/clk/gib,3), disk_per_byte=round((d1-d0)/j["bytes"],3), build=sys.argv[11], gets_per_GiB=round((g1-g0)/gib,1))))' \
                "$out" $d0 $d1 $c0 $c1 $CLK $t1 $t0 $n $r "$(cat $t/build.id)" $g0 $g1 | tee -a $OUT/arms.jsonl
        done
    done; done
    echo CLIENT_DONE
    ;;
esac
