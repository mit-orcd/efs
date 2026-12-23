#!/bin/bash
# Run: bash scripts/evidence/a14-create/a14-remote.sh member SLOT TRANSPORT ADDR SEED OR mount TRANSPORT ADDR OR matrix TRANSPORT PLACEMENT FIRST SECOND THIRD. Page: docs/status/2026-12/a14-lock-physical-empty-create-baseline.md.
set -euo pipefail
p=/tmp/efs/logs/65d80c3478ad-sol-roadmap/a14-lock-sol-roadmap-01a296fd
b="$HOME/efs/src/65d80c3478ad-sol-roadmap-pinned"
run=a14-lock-sol-roadmap-01a296fd
mode=$1; shift
case "$mode" in
member)
 slot=$1 t=$2 addr=$3 seed=$4
 test "$(findmnt -M "$slot" -n -o FSTYPE)" = xfs
 test -w "$slot"
 test -z "$(ss -Hln 'sport = :28468')"
 mkdir -- "$slot/$run-$t"
 set -o noclobber
 printf "%s\n" "$$" > "$p/$t-member.pid"
 export EFS_TRANSPORT=$t EFS_RDMA_DEV=mlx5_2
 if [[ $seed == - ]]; then
   exec "$b/efsd" "$addr:28468" "$slot/$run-$t" --quota 10G --discovery-port 0
 fi
 exec "$b/efsd" --join "$seed:28468" --listen "$addr:28468" "$slot/$run-$t" --quota 10G --discovery-port 0
 ;;
mount)
 t=$1 addr=$2
 mount=/data1/efs/mounts/$run-$t
 test "$(findmnt -M /data1 -n -o FSTYPE)" = xfs
 mkdir -- "$mount"
 export EFS_TRANSPORT=$t EFS_RDMA_DEV=mlx5_0 TMPDIR="$p"
 exec "$b/efs-fuse" "$addr:28468" "$mount" -f
 ;;
matrix)
 t=$1 placement=$2 first=$3 second=$4 third=$5
 shift 5
 export EFS_TRANSPORT=$t EFS_RDMA_DEV=mlx5_0 TMPDIR="$p"
 mount=/data1/efs/mounts/$run-$t
 status() {
   for addr in "$first" "$second" "$third"; do "$b/efs-mgmt" raft-status "$addr:28468"; done
 }
 for rep in 1 2 3; do
   if (( rep % 2 )); then dirs=(1 64); syncs=(0 1); else dirs=(64 1); syncs=(1 0); fi
   for w in 1 8 64; do
     for sync in "${syncs[@]}"; do
       for d in "${dirs[@]}"; do
         name="mounted-$placement-$rep-$w-$sync-$d"
         python3 "$p/v3/a14-create-cell.py" setup "$mount" "$name" "$d" "$w" "$sync"
         sleep 1
         date +%s.%N > "$p/$t-$name-idle-start"
         status > "$p/$t-$name-idle-before"
         sleep 2
         status > "$p/$t-$name-before"
         date +%s.%N > "$p/$t-$name-start"
         python3 "$p/v3/a14-create-cell.py" run "$mount" "$name" "$d" "$w" "$sync"
         date +%s.%N > "$p/$t-$name-end"
         status > "$p/$t-$name-after"
         test "$(find "$mount/$name" -type f -printf x | wc -c)" = 1024
         test -z "$(find "$mount/$name" -type f ! -size 0c -print -quit)"
       done
     done
     for d in "${dirs[@]}"; do
       id=$((1000000 + 10000*rep + 100*w + d + 100000*(placement == 2)))
       "$b/efs-bench" "$first:28468" --meta --dirs "$d" --files 1024 --workers "$w" --id "$id" --phases mkdir,create --keep
     done
   done
 done
 ;;
esac
