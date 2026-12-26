#!/bin/bash
# fsync-sep-host.sh WHO COMMIT RUN VARIANT [IP...] on ORCD; VARIANT plain|diag. Client on fcstor006, one member on each
# of fcstor008, 009, 011 (one drive each), TCP over InfiniBand addresses. Removes nothing.
#   build COMMIT RUN VARIANT      (on fcstor006)
#   member COMMIT RUN VARIANT MY_IP SEED_IP      (on each member; the seed first)
#   client COMMIT RUN VARIANT SEED_IP            (on fcstor006)
#   stop COMMIT RUN VARIANT                      (on each member)
set -euo pipefail
who=$1; C=$2; R=$3; V=$4
W=$HOME/orcd/scratch/efs/fsync-split/$R; T=$W/$V/tree; L=$W/$V/logs; D=/data1/05/$R-$V
export EFS_TRANSPORT=tcp
case $who in
build)
    mkdir -p $W/$V $L; mkdir $T
    git -C $HOME/orcd/scratch/efs/efs-src.git archive $C Makefile include src deps tests scripts | tar -x -C $T
    flag=; [ $V = diag ] && flag=EFS_PUT_PHASE_DIAGNOSTICS=1
    (cd $T && make -j32 EFS_GIT_ID=$C $flag efsd efs-fuse efs-mgmt) > $L/build.log 2>&1
    [ $V = plain ] || cc -I$T/include -I$T/src/client -o $L/pp_read $T/scripts/soak/put_phase_read.c
    echo "built $V: $(nm $T/efs-fuse | grep -c __wrap_) wrappers, $(sha256sum $T/efsd $T/efs-fuse | cut -c1-16 | tr '\n' ' ')" ;;
member)
    ip=$5; seed=$6
    grep -q ' /data1/05 ' /proc/mounts
    mkdir $D $D/store $D/tmp; export TMPDIR=$D/tmp
    if [ $ip = $seed ]; then $T/efsd --init-cluster $ip:19790 $D/store > $L/init.log 2>&1; args=$ip:19790
    else args="--join $seed:19790 --listen $ip:19790"; fi
    nohup $T/efsd $args $D/store --quota 60G --discovery-port 0 > $L/$(hostname -s).log 2>&1 < /dev/null &
    echo $! > $D/pid; sleep 2; kill -0 $(cat $D/pid); echo "member $(hostname -s) $V pid $(cat $D/pid)" ;;
client)
    seed=$5; S=$seed:19790; M=/tmp/efs/mounts/$R-$V
    grep -q ' /data1/05 ' /proc/mounts
    mkdir $D $D/tmp $M; export TMPDIR=$D/tmp
    fpid=; trap '! mountpoint -q $M || fusermount3 -u $M; [ -z "$fpid" ] || wait $fpid || true' EXIT
    ok=; for _ in $(seq 120); do $T/efs-mgmt raft-mkfs $S >> $L/mkfs.log 2>&1 && { ok=1; break; }; sleep 0.5; done; [ -n "$ok" ]; formed=$(date +%s)
    sleep 60
    [ $V = diag ] && export EFS_RPC_PROF=1 EFS_PUT_PHASE_PATH=$D/pp.map
    $T/efs-fuse $S $M -f > $L/fuse.log 2>&1 < /dev/null & fpid=$!
    for _ in $(seq 300); do mountpoint -q $M && break; sleep 0.1; done; mountpoint -q $M
    $T/efs-mgmt raft-status $S > $L/status-before.txt 2>&1 || true
    snap() { [ $V = diag ] || return 0; sleep 2.2; stat $M/no-such-$1 2>/dev/null || true; sleep 0.3
      echo "== $1"; grep FSYNC-SPLIT $L/fuse.log | tail -1; grep RPC-PROF $L/fuse.log | tail -1; $L/pp_read 3 $fpid 3< $D/pp.map; }
    mkdir $M/c0 $M/c1 $M/c2 $M/c3
    python3 $HOME/orcd/scratch/efs/fsync-split/calls.py createsync $M/c0 500
    for r in 1 2 3; do echo "round $r age=$(($(date +%s) - formed))s"; snap before$r
      python3 $HOME/orcd/scratch/efs/fsync-split/calls.py createsync $M/c$r 3000; snap after$r; done
    $T/efs-mgmt raft-status $S > $L/status-after.txt 2>&1 || true
    echo CLIENT-DONE ;;
stop)
    p=$(cat $D/pid)
    [ "$(readlink /proc/$p/exe)" = "$(readlink -f $T/efsd)" ] || { echo "pid $p is not my efsd"; exit 1; }
    kill $p; for _ in $(seq 300); do kill -0 $p 2>/dev/null || break; sleep 0.1; done
    kill -0 $p 2>/dev/null && { echo "STILL RUNNING $p"; exit 1; }
    [ $V = plain ] || { echo "== $(hostname -s)"; grep COMMIT-SPLIT $L/$(hostname -s).log | sed -n '1p;$p'; }
    echo stopped ;;
esac
