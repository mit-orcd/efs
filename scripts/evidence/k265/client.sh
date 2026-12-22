#!/bin/bash
# K265: on the client (fcstor003). client.sh SEED fill | sum | arms ROUNDS
#   fill: mkfs, one 16 GiB file "big", writes its sha256 to $W/big.sha
#   sum : whole-file sha256 through a fresh mount
#   arms: alternated rounds; each arm a fresh mount, 30 s of reads, one JSON line per arm
#         arms (per round, order rotated): r16 = 16 readers x 1 GiB lanes over 16 GiB;
#         r32 = 32 readers x 512 MiB lanes over 16 GiB; r16h = 16 readers x 512 MiB lanes over the first 8 GiB.
set -euo pipefail
W=$HOME/efs-k265
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2
SEED=$1
MODE=$2
M=/tmp/k265-$USER/mnt
LOG=$W/results
MEMBERS=${MEMBERS:?space separated ip:port of the four members}
SECS=${SECS:-30}
GiB=$((1 << 30))
CLK=$(getconf CLK_TCK)
mkdir -p $LOG /tmp/k265-$USER

mnt() {
    mkdir -p $M
    $W/head/efs-fuse $SEED $M -f > /tmp/k265-$USER/fuse.log 2>&1 < /dev/null &
    FUSE_PID=$!
    for _ in $(seq 300); do mountpoint -q $M && return; kill -0 $FUSE_PID; sleep 0.1; done
    return 1
}
unmnt() { fusermount3 -u $M; wait $FUSE_PID; }
disk_read() { for m in $MEMBERS; do $W/head/efs-mgmt io-stats $m; done | awk '$1=="disk_read"{split($3,a,"=");s+=a[2]}END{printf "%.0f\n",s}'; }
# utime+stime of the efs-fuse process in clock ticks
cpu_ticks() { awk '{print $14+$15}' /proc/$FUSE_PID/stat; }

arm() { # name readers span lane_bytes_note
    local name=$1 n=$2 span=$3 round=$4
    mnt
    local d0 c0 t0 out d1 c1 t1
    d0=$(disk_read); c0=$(cpu_ticks); t0=$(date +%s.%N)
    out=$($W/lanes $n $span $SECS $M/big)
    t1=$(date +%s.%N); c1=$(cpu_ticks); d1=$(disk_read)
    unmnt
    python3 -c '
import json,sys
j=json.loads(sys.argv[1]); a=sys.argv[2:]
d0,d1,c0,c1,clk=map(float,a[0:5]); wall=float(a[5])-float(a[6])
j.update(arm=a[7], round=int(a[8]), client_cpu_s=(c1-c0)/clk, client_cpu_per_GiB_s=((c1-c0)/clk)/(j["bytes"]/2**30),
         member_disk_read_bytes=d1-d0, member_disk_per_app_byte=(d1-d0)/j["bytes"], wall_s=wall)
print(json.dumps(j))' "$out" $d0 $d1 $c0 $c1 $CLK $t1 $t0 $name $round
}

case $MODE in
fill)
    $W/head/efs-mgmt raft-mkfs $SEED
    mnt
    dd if=/dev/urandom bs=1M count=16384 iflag=fullblock status=none | tee >(sha256sum > $W/big.sha) |
        dd of=$M/big bs=1M iflag=fullblock conv=fsync status=none
    unmnt
    cat $W/big.sha
    ;;
sum)
    mnt
    dd if=$M/big bs=1M iflag=fullblock status=none | sha256sum
    unmnt
    ;;
arms)
    ROUNDS=${3:-5}
    for r in $(seq $ROUNDS); do
        case $((r % 3)) in
        1) order="r16 r32 r16h" ;;
        2) order="r32 r16h r16" ;;
        0) order="r16h r16 r32" ;;
        esac
        for a in $order; do
            case $a in
            r16)  arm "$a" 16 $((16*GiB)) $r ;;
            r32)  arm "$a" 32 $((16*GiB)) $r ;;
            r16h) arm "$a" 16 $((8*GiB))  $r ;;
            esac | tee -a $LOG/arms.jsonl
        done
    done
    ;;
esac
