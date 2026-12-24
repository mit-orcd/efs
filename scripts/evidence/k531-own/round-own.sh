#!/bin/bash
# K531 own round, the owner's k531_mib3 loop: fresh clients a and b up before the load, 200 empty files, one 60 s load, unmount, fresh mount c checks.
# round-own.sh ARM K SEED. Stuck = close() EIO (reply-eio ll_flush), UNMOUNT DATA LOSS, or client exit 1.
set -uo pipefail
ARM=$1; K=$2; SEED=$3
case $ARM in
plain) T=$HOME/orcd/scratch/efs/k531-own/plain;; prn) T=$HOME/orcd/scratch/efs/k531-own/prn;; one) T=$HOME/orcd/scratch/efs/k531-own/one;; *) exit 2;;
esac
L=$HOME/orcd/scratch/efs/k473g-1223/load; P=$HOME/orcd/scratch/efs/k473g-1223/check.py
RUN=k531-10-r4; ID=$ARM-r$K; M=/tmp/efs/mounts/$RUN/$ID; OUT=$HOME/orcd/scratch/efs/k531-own/out/$ID; LOG=$OUT/round.log
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2 LD_LIBRARY_PATH=$HOME/efs/libfuse/3.18.3/lib
mkdir -p $M/a $M/b $M/c $OUT; now(){ date -u +%FT%T; }
$T/efs-fuse $SEED $M/a -f > $OUT/a.log 2>&1 < /dev/null & PA=$!
$T/efs-fuse $SEED $M/b -f > $OUT/b.log 2>&1 < /dev/null & PB=$!
for _ in $(seq 300); do mountpoint -q $M/a && mountpoint -q $M/b && break; sleep 0.1; done
mountpoint -q $M/a && mountpoint -q $M/b || { echo "$(now) MOUNT_FAILED" >> $LOG; exit 1; }
f=$M/a/$ARM-$K; head -c 1048576 /dev/urandom > $f && sync $f || { echo "$(now) CREATE_FAILED" >> $LOG; exit 1; }
c=$M/a/cand; mkdir $c && for i in $(seq 200); do : > $c/$i; done
echo "$(now) LOAD start" >> $LOG
K473_BYTES=1048576 timeout 900 $L 60 $f $f > $OUT/load.json 2> $OUT/load.err; r=$?; echo "$(now) LOAD rc=$r" >> $LOG
W=$(grep -o '"writes":[0-9]*' $OUT/load.json | grep -o '[0-9]*$'); echo "writes=$W" >> $LOG
fusermount3 -u $M/b; wait $PB 2>/dev/null; r=$?; echo "$(now) UNMOUNT b rc=$r" >> $LOG
fusermount3 -u $M/a; r=$?; echo "$(now) UNMOUNT a rc=$r" >> $LOG
for i in $(seq 240); do kill -0 $PA 2>/dev/null || break; sleep 1; done
if kill -0 $PA 2>/dev/null; then echo "$(now) CLIENT_STILL_RUNNING" >> $LOG; for i in $(seq 600); do kill -0 $PA 2>/dev/null || break; sleep 1; done; fi
wait $PA 2>/dev/null; CR=$?; echo "$(now) CLIENT_EXIT rc=$CR" >> $LOG
$T/efs-fuse $SEED $M/c -f > $OUT/c.log 2>&1 < /dev/null & PC=$!
for _ in $(seq 300); do mountpoint -q $M/c && break; sleep 0.1; done
timeout 300 python3 $P $M/c/$ARM-$K $W > $OUT/check.txt 2>&1; echo "CHECK rc=$?" >> $LOG
fusermount3 -u $M/c; wait $PC 2>/dev/null
ll=$(grep -c 'reply-eio call=ll_flush' $OUT/a.log); um=$(grep -c 'UNMOUNT DATA LOSS' $OUT/a.log)
orig=$(grep -o 'original_words=[0-9]*' $OUT/check.txt | awk -F= '{s+=$2} END {print s+0}')
rerr=$(grep -o '"errors":[0-9]*' $OUT/load.json | grep -o '[0-9]*$' | head -1)
stuck=0; { [ "$ll" -gt 0 ] || [ "$um" -gt 0 ] || [ "$CR" = 1 ]; } && stuck=1
echo "ROUND_RESULT arm=$ARM k=$K stuck=$stuck close_eio=$ll unmount_loss=$um client_rc=$CR original_words=$orig writes=$W reader_errors=$rerr" | tee -a $LOG
