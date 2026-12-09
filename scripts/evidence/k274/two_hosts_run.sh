#!/bin/bash
# K274 gate case 6, one host (script on stdin via the orcd helper): two_hosts_run.sh ROLE SIDE SEED PEER ROUNDS
# env W (trees W/head, W/base), T (scratch dir), DEV. Mounts the SIDE's efs-fuse, runs two_hosts.py, unmounts.
set -uo pipefail
role=$1 side=$2 seed=$3 peer=$4 rounds=$5
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=${DEV:-mlx5_0} EFS_DCACHE_TRACE=1
mnt=$T/mnt-$side; log=$T/fuse-$side-$role.log; mkdir -p $mnt
$W/$side/efs-fuse $seed $mnt > $log 2>&1 < /dev/null; mountpoint -q $mnt || { echo "mount failed, $log"; exit 1; }
pid=$(pgrep -f "^$W/$side/efs-fuse $seed $mnt\$")
python3 $W/head/scripts/evidence/k274/two_hosts.py $role $mnt $peer $rounds
echo "K274G6 role=$role side=$side lazy-store=$(grep -c ' lazy-store ' $log) errors=$(grep -c 'flush-fail\|I/O error\|report-stuck' $log)"
fusermount3 -u $mnt; while [ -e /proc/$pid/exe ]; do sleep 0.2; done
