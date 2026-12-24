#!/bin/bash
# Three members on one host, two stores each, RDMA, EFS_FAULTS efsd for the REPORT hold. pair_members.sh start|stop
# Set: T (tree with tests/faults/efsd and efs-mgmt), OUT (shared dir: logs, pids, pause files), IP, PORT, DEV,
#      SLOTS (six /data1/NN numbers, two per member), RUN (run directory name)
set -uo pipefail
: "${T:?}" "${OUT:?}" "${IP:?}" "${PORT:?}" "${DEV:?}" "${SLOTS:?}" "${RUN:?}"
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=$DEV EFS_FAULT_REPORT_PAUSE_FILE=$OUT/pause
read -r -a S <<<"$SLOTS"
case $1 in
start)
    [ ${#S[@]} = 6 ] || { echo "SLOTS needs six"; exit 1; }
    mkdir -p "$OUT/members"
    for i in 0 1 2; do
        stores=""
        for s in ${S[$((2 * i))]} ${S[$((2 * i + 1))]}; do
            d=/data1/$s/$RUN
            mountpoint -q /data1/$s && [ -w /data1/$s ] && [ ! -e $d ] || { echo "STOP slot /data1/$s or $d" >&2; exit 1; }
            mkdir -p $d/store || exit 1
            stores=$stores${stores:+,}$d/store
        done
        p=$((PORT + i))
        if [ $i = 0 ]; then
            "$T"/tests/faults/efsd --init-cluster $IP:$p $stores --quota 60G --discovery-port 0 >"$OUT/init.log" 2>&1 </dev/null || exit 1
            args=$IP:$p
        else
            args="--join $IP:$PORT --listen $IP:$p"
        fi
        nohup "$T"/tests/faults/efsd $args $stores --quota 60G --discovery-port 0 >"$OUT/members/m$i.log" 2>&1 </dev/null &
        echo $! >"$OUT/m$i.pid"
        sleep 2
        kill -0 $! || { echo "member $i died"; tail -5 "$OUT/members/m$i.log"; exit 1; }
    done
    sleep 10 # the members form first; an earlier mkfs was refused
    "$T"/efs-mgmt raft-mkfs $IP:$PORT
    echo "MKFS rc=$?"
    # NFS: a member sees the client host's new gate file about 30-60 s late unless the directory is read
    nohup sh -c 'while :; do ls -f "$0" >/dev/null; sleep 0.2; done' "$OUT" >/dev/null 2>&1 </dev/null &
    echo $! >"$OUT/poll.pid"
    ;;
stop) # only the three pids this script wrote; stores are kept
    for i in 0 1 2; do
        p=$(cat "$OUT/m$i.pid" 2>/dev/null) || continue
        grep -q "$RUN" /proc/$p/cmdline 2>/dev/null && kill $p
        for _ in $(seq 300); do kill -0 $p 2>/dev/null || break; sleep 0.1; done
        ! kill -0 $p 2>/dev/null || { echo "member $i pid $p still running"; exit 1; }
    done
    p=$(cat "$OUT/poll.pid" 2>/dev/null) && grep -qF "$OUT" /proc/$p/cmdline 2>/dev/null && kill $p # the loop names only OUT
    echo STOPPED
    ;;
esac
