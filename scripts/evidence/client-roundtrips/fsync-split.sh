#!/bin/bash
# fs-run.sh COMMIT RUN : three loopback members and one TCP mount on this host, 4 KiB create+write+fsync+close.
set -euo pipefail
C=$1; R=$2; D=/data1/05/$R; M=/tmp/efs/mounts/$R; W=$HOME/orcd/scratch/efs/fsync-split/$R; T=$W/tree; L=$W/logs
grep -q ' /data1/05 ' /proc/mounts
mkdir $D $M; mkdir -p $W; mkdir $T $L $D/tmp $D/s1 $D/s2 $D/s3
export TMPDIR=$D/tmp EFS_TRANSPORT=tcp
git -C $HOME/orcd/scratch/efs/efs-src.git archive $C Makefile include src deps tests scripts | tar -x -C $T
(cd $T && make -j32 EFS_GIT_ID=$C EFS_PUT_PHASE_DIAGNOSTICS=1 efsd efs-fuse efs-mgmt) > $L/build.log 2>&1
cc -I$T/include -I$T/src/client -o $L/pp_read $T/scripts/soak/put_phase_read.c
cp $HOME/orcd/scratch/efs/fsync-split/calls.py $L/calls.py
nm $T/efs-fuse | grep -c '__wrap_' ; sha256sum $T/efsd $T/efs-fuse | cut -c1-16
S=127.0.0.1:19790; pids=; fpid=
stop() { ! mountpoint -q $M || fusermount3 -u $M || true; [ -z "$fpid" ] || wait $fpid || true
         for p in $pids; do kill $p 2>/dev/null || true; done
         for p in $pids; do for _ in $(seq 300); do kill -0 $p 2>/dev/null || break; sleep 0.1; done; kill -0 $p 2>/dev/null && echo "STILL RUNNING $p"; done; }
trap stop EXIT
$T/efsd --init-cluster $S $D/s1 > $L/init.log 2>&1
$T/efsd $S $D/s1 --quota 60G --discovery-port 0 > $L/n1.log 2>&1 < /dev/null & pids="$!"
sleep 1
for i in 2 3; do $T/efsd --join $S --listen 127.0.0.1:1979$((i-1)) $D/s$i --quota 60G --discovery-port 0 > $L/n$i.log 2>&1 < /dev/null & pids="$pids $!"; done
ok=; for _ in $(seq 120); do $T/efs-mgmt raft-mkfs $S >> $L/mkfs.log 2>&1 && { ok=1; break; }; sleep 0.5; done; [ -n "$ok" ]; formed=$(date +%s)
sleep 60   # no measured write before the members are 60 s old
EFS_RPC_PROF=1 EFS_PUT_PHASE_PATH=$D/pp.map $T/efs-fuse $S $M -f > $L/fuse.log 2>&1 < /dev/null & fpid=$!
for _ in $(seq 300); do mountpoint -q $M && break; sleep 0.1; done; mountpoint -q $M
$T/efs-mgmt raft-status $S > $L/status-before.txt 2>&1 || true
snap() { sleep 2.2; stat $M/no-such-$1 2>/dev/null || true; sleep 0.3; echo "== $1 age=$(($(date +%s) - formed))s"
  grep FSYNC-SPLIT $L/fuse.log | tail -1; grep RPC-PROF $L/fuse.log | tail -1; $L/pp_read 3 $fpid 3< $D/pp.map; }
mkdir $M/c0 $M/c1 $M/c2 $M/c3
python3 $L/calls.py createsync $M/c0 500
for r in 1 2 3; do snap before$r; python3 $L/calls.py createsync $M/c$r 3000; snap after$r; done
$T/efs-mgmt raft-status $S > $L/status-after.txt 2>&1 || true
for i in 1 2 3; do echo "== n$i"; grep COMMIT-SPLIT $L/n$i.log; grep -c . $L/n$i.log; done
echo FS-DONE
