#!/bin/bash
# 1.0.2 release run, the cells beside the parts, as 1.0.1 ran them at e94194048dd9. Nothing is removed by this script
# (the k14 cell lifts its own fault file; the k54 test is run with --keep).
#   k14c5  fstor007 (mlx5_0): k14 phases 1-7 over TCP and RDMA (the k14-torn-read lines of task-ey tcp-h02/rdma-h02.cmds,
#          as gate101_missing/run.sh ran them) and c5's forced stop of a fenced mount (its function of
#          gate101_missing_cells.sh, byte-identical to 1.0.1's m101.sh; claude/gate101-missing-cells 31473cc638).
#   ot     fcstor004, TCP: sigkill-8k twice (the line of tcp-h01.cmds) and tests/live/k54_member_down_unmount.py,
#          20 runs with one member down, then 1 with two down (it must fail closed).
# Left out as 1.0.1 left them: k14 "4 5 6" out of order, the other c5 steps, the probes.
# Usage: pcells.sh k14c5|ot COMMIT [HOST]
. "$(dirname "$0")/common.sh"
# cell_cmd FILE NAME: the command of one row of a task-ey cmds file of the tested tree
cell_cmd() { awk -F'\t' -v n="$2" '$1 == n { print $3; exit }' "$T/scripts/evidence/task-ey/controller/h/$1"; }
# run_cell NAME RUNDIR FILE ROW: the row's command from the tree's root, with S (tree), F (fault tree) and T (run dir)
run_cell() {
    local cmd r; cmd=$(cell_cmd $3 $4); [ -n "$cmd" ] || { echo "CELL $1 FAIL: no row $4 in $3"; return 1; }
    mkdir -p $2 || return 1
    (tree=$T; export S=$tree F=$D/faults T=$2 MEMBER_PROOF=1; cd $tree && timeout 1500 bash -c "$cmd") > $D/$1.out 2>&1; r=$?
    cat $D/$1.out; echo "CELL $1 rc=$r $(date +%T)"; return $r
}
# c5: from 1.0.1's m101.sh; only its directories follow the part's STORE, MROOT and TMPDIR
c5() {
  local d=$STORE/c5 m=$MROOT/c5 p=19720 seed=127.0.0.1:19721 i ep uuid epoch text r pid t0 t1
  mkdir -p $STORE/othertmp $d/n1 $d/n2 $d/n3 $d/logs $m/peer $m/fence || return 1
  for i in 1 2 3; do ss -ltnH "sport = :$((p+i))" | grep -q . && { echo "port $((p+i)) in use"; return 1; }; done
  $T/efsd --init-cluster $seed $d/n1 >> $d/logs/efsd-n1.log 2>&1
  for i in 1 2 3; do
    ep=127.0.0.1:$((p+i))
    if [ $i = 1 ]; then set -- $ep $d/n1; else set -- --join $seed --listen $ep $d/n$i; fi
    nohup $T/efsd "$@" --quota 4G --discovery-port 0 >> $d/logs/efsd-n$i.log 2>&1 &
    echo $! > $d/logs/n$i.pid; sleep 1
  done
  for i in $(seq 60); do $T/efs-mgmt raft-mkfs $seed 2>&1 | grep -q 'raft-mkfs rc=0 ' && break; sleep 1; done
  for i in peer fence; do
    (cd $T && EFS_TRANSPORT=tcp EFS_FUSE_LOG=$d/logs/fuse-$i.log ./scripts/client.sh $seed $m/$i) >> $d/logs/client-$i.out 2>&1 && findmnt -rn $m/$i >/dev/null || { echo "FAIL mount $i"; cat $d/logs/client-$i.out; return 1; }
  done
  text=$(grep -o 'session uuid=[0-9a-f]* epoch=[0-9]*' $d/logs/fuse-fence.log | tail -1); uuid=${text#*uuid=}; uuid=${uuid% *}; epoch=${text##*=}
  [ -n "$uuid" ] && [ -n "$epoch" ] || { echo "FAIL no session uuid in the fence mount log"; return 1; }
  echo "fence mount session $uuid epoch $epoch"
  python3 $T/scripts/stage2_helpers.py c5-prepare --dir $m/peer/c5 | tail -c 300; echo
  for i in $(seq 12); do
    text=$($T/efs-mgmt raft-session $seed fence $uuid 2>&1); echo "fence try $i: $text"
    echo "$text" | grep -q 'status=0\b' && echo "$text" | grep -q "epoch=$((epoch+1))\b" && echo "$text" | grep -q state=1 && break; sleep 10
  done
  python3 $T/scripts/stage2_helpers.py c5-mutate --dir $m/fence/c5 --expect eio > $d/logs/mutate-fence.json; r=$?; echo "fenced mutations rc=$r $(tail -c 900 $d/logs/mutate-fence.json)"
  [ $r = 0 ] || return 1
  python3 $T/scripts/stage2_helpers.py c5-mutate --dir $m/peer/c5 --expect ok > $d/logs/mutate-peer.json; echo "peer mutations rc=$?"
  grep -m1 fenced $d/logs/fuse-fence.log || { echo "FAIL fence never logged"; return 1; }
  pid=$(pgrep -u $(id -u) -f "efs-fuse .* $m/fence( |\$)"); echo "fenced client pid $pid; sockets: $(ls $TMPDIR)"
  [ -n "$pid" ] || { echo "FAIL no client process before the stop"; return 1; }
  # control: the gate's mistake (another TMPDIR) must be refused, so the check below can fail
  (cd $T && TMPDIR=$STORE/othertmp timeout 180 ./scripts/client.sh stop --force-discard $m/fence) 2>&1; r=$?
  echo "CONTROL wrong TMPDIR: rc=$r client_alive=$(kill -0 $pid 2>/dev/null && echo yes || echo no) mounted=$(grep -c " $m/fence " /proc/mounts)"
  kill -0 $pid 2>/dev/null && grep -q " $m/fence " /proc/mounts || { echo "FAIL the control changed the client; STOP skipped"; return 1; }
  t0=$(date +%s.%N); (cd $T && timeout 180 ./scripts/client.sh stop --force-discard $m/fence) 2>&1; r=$?; t1=$(date +%s.%N)
  echo "STOP rc=$r seconds=$(echo "$t1 - $t0" | bc) client_alive=$(kill -0 $pid 2>/dev/null && echo yes || echo no) efs_fuse_on_path=$(pgrep -u $(id -u) -fc "efs-fuse .* $m/fence( |\$)") mounted=$(grep -c " $m/fence " /proc/mounts)"
  cp -r $d/logs $D/c5-logs
  if grep -q " $m/fence " /proc/mounts; then echo "LEFT the fence mount, its client and the three daemons are kept"; return 1; fi
  (cd $T && timeout 180 ./scripts/client.sh stop $m/peer) 2>&1
  for i in 1 2 3; do kill $(cat $d/logs/n$i.pid 2>/dev/null) 2>/dev/null; done
  [ $r = 0 ] && ! kill -0 $pid 2>/dev/null && ! grep -q " $m/fence " /proc/mounts
}
body_k14c5() {
    [ -n "$RDMA_DEV" ] || { echo "no RDMA device on this host" > $D/notrun.txt; return 3; }
    gate_faults || return 1
    make -j16 -C $T efsd efs-fuse efs-mgmt > $D/build.log 2>&1 || return 1
    make -j16 EFS_FAULTS=1 -C $FAULTS efsd > $D/faults-build.log 2>&1 || return 1
    gate_hooks plain $T/efsd $T/efs-fuse && gate_hooks faults $FAULTS/efsd || return 1
    export EFS_TRANSPORT=tcp
    local rc=0
    run_cell k14tcp $STORE/k14t tcp-h02.cmds k14-torn-read || rc=1
    EFS_RDMA_DEV=$RDMA_DEV run_cell k14rdma $STORE/k14r rdma-h02.cmds k14-torn-read || rc=1
    c5 > $D/c5.out 2>&1; local r=$?
    cat $D/c5.out; echo "CELL c5 rc=$r $(date +%T)"; [ $r = 0 ] || rc=1
    return $rc
}
body_ot() {
    export EFS_TRANSPORT=tcp
    case $STORE in /data1/[0-9][0-9]/*) export EFS_MOUNT_ROOT=/tmp/efs/mounts/p$RUNID; mkdir -p $EFS_MOUNT_ROOT;; esac   # D117
    gate_faults || return 1   # run_cell exports F; neither cell starts a fault binary from it
    make -j16 -C $T all efsd efs-fuse efs-mgmt tests/faults/efsd > $D/build.log 2>&1 || return 1
    local rc=0 i
    for i in 1 2; do run_cell sigkill-$i $STORE/sk$i tcp-h01.cmds sigkill-8k || rc=1; done
    for i in "k54 --runs 20" "k54-down2 --runs 1 --down 2"; do
        set -- $i; local n=$1; shift
        (cd $T && timeout 1500 python3 tests/live/k54_member_down_unmount.py "$@" --keep) > $D/$n.out 2>&1; local r=$?
        tail -4 $D/$n.out; echo "CELL $n rc=$r $(tail -20 $D/$n.out | grep -m1 -E '^(PASS|FAIL) ')"; [ $r = 0 ] || rc=1
    done
    return $rc
}
case ${1:-} in k14c5) H=fstor007; M=45;; ot) H=fcstor004; M=15;; *) echo "usage: pcells.sh k14c5|ot COMMIT [HOST]"; exit 2;; esac
G=$1; shift
case "${2:-}" in ""|--small) HOST_ARG=$H;; *) HOST_ARG=$2; set -- "$1" "${@:3}";; esac
gate_main p$G "$HOST_ARG" cluster $M "1.0.2 gate: added cells ($G)" body_$G "$@"
