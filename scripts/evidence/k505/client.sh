#!/bin/bash
# K505 count, on the client host. client.sh TREE SEED form|write|read
# 12 mounts, 8 writers each, MIB MiB a file (default 256); read reads every file back on a fresh mount and compares.
# The counters are in the members' logs ("K505 " lines, cumulative): take the last ones after each phase.
set -euo pipefail
# node9900: RDEV=mlx5_0 M=/data1/efs/mounts/<run> W=/data1/efs/runs/<run>/k505
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=${RDEV:-mlx5_2}
tree=$1 seed=$2 phase=$3
M=${M:-/tmp/efs/mounts/k505} W=${W:-/tmp/efs/runs/k505} NM=12 NW=8 MIB=${MIB:-256}
mkdir -p $M $W
if [ "$phase" = form ]; then
    for _ in $(seq 120); do "$tree/efs-mgmt" raft-mkfs "$seed" >>$W/mkfs.log 2>&1 && { echo formed; exit 0; }; sleep 0.5; done
    tail -3 $W/mkfs.log; exit 1
fi
[ -f $W/src ] || head -c $((MIB << 20)) /dev/urandom >$W/src
want=$(sha256sum <$W/src)
trap 'for i in $(seq $NM); do mountpoint -q $M/m$i && fusermount3 -u $M/m$i || true; done' EXIT
for i in $(seq $NM); do
    mkdir -p $M/m$i
    ! mountpoint -q $M/m$i || { echo "$M/m$i already mounted" >&2; exit 1; }
    "$tree/efs-fuse" "$seed" $M/m$i -f >$W/fuse-$i.log 2>&1 </dev/null &
    for _ in $(seq 300); do mountpoint -q $M/m$i && break; sleep 0.1; done
    mountpoint -q $M/m$i
done
pids=()
for i in $(seq $NM); do
    for w in $(seq $NW); do
        f=$M/m$i/f$i-$w
        if [ "$phase" = write ]; then
            dd if=$W/src of=$f bs=1M conv=fsync status=none &
        else
            { [ "$(sha256sum <$f)" = "$want" ]; } &
        fi
        pids+=($!)
    done
done
bad=0
for p in "${pids[@]}"; do wait $p || bad=$((bad + 1)); done
echo "$phase files=${#pids[@]} failed=$bad"
[ $bad = 0 ]
