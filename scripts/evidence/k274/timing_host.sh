#!/bin/bash
# K274 timing, script on stdin of each host. W holds the built trees base/ and head/ (shared home).
#   timing_host.sh start N SEED|-   one member (N = 1 or 2 on this host), stores on three data slots
#   timing_host.sh stop             this host's two members, and its listed store directories
#   timing_host.sh run SIDE LABEL [check]   client: unaligned rewrite, aligned rewrite, new file
set -euo pipefail
W=${W:-$HOME/k274b} RUN=${RUN:-k274b-$USER} T=${T:-/tmp/k274b} SEEDF=${SEEDF:-$HOME/k274b/seed} MIB=${MIB:-2048}
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=${EFS_RDMA_DEV:-mlx5_2}
case $1 in
start)
    mkdir -p $T
    slots="08 09 10"; [ $2 = 1 ] || slots="11 12 13"
    stores=
    for s in $slots; do
        mountpoint -q /data1/$s && [ -w /data1/$s ] && [ ! -e /data1/$s/$RUN ] || { echo "slot /data1/$s unusable"; exit 1; }
        mkdir /data1/$s/$RUN /data1/$s/$RUN/store
        stores=$stores${stores:+,}/data1/$s/$RUN/store
    done
    ip=$(ip -4 -o addr show ibs1f0 | awk '{sub("/.*","",$4); print $4}'); port=$((19739 + $2))
    [ -z "$(ss -ltnH "sport = :$port")" ] || { echo "port $port busy"; exit 1; }
    if [ $3 = - ]; then args="$ip:$port"; else args="--join $3 --listen $ip:$port"; fi
    nohup $W/head/efsd $args $stores --quota 60G --discovery-port 0 > $T/efsd$2.log 2>&1 < /dev/null &
    echo $! > $T/efsd$2.pid; sleep 2; kill -0 $!; echo $ip:$port ;;
stop)
    for n in 1 2; do
        [ -s $T/efsd$n.pid ] || continue
        p=$(cat $T/efsd$n.pid)
        case "$(readlink /proc/$p/exe || true)" in */k274b/head/efsd) kill $p; while [ -e /proc/$p/exe ]; do sleep 0.2; done ;; esac
        rm -f $T/efsd$n.pid
    done
    for s in 08 09 10 11 12 13; do [ ! -d /data1/$s/$RUN ] || rm -rf /data1/$s/$RUN; done ;;
run)
    side=$2 label=$3 seed=$(cat $SEEDF) mnt=$T/mnt
    mkdir -p $mnt
    pid() { pgrep -f "^$W/$side/efs-fuse $seed $mnt\$"; }
    mnt_up() { env ${TRACE:+EFS_DCACHE_TRACE=1} $W/$side/efs-fuse $seed $mnt >> $T/fuse-$label.log 2>&1 < /dev/null && mountpoint -q $mnt || { echo "mount failed, $T/fuse-$label.log"; exit 1; }; }
    mnt_down() { p=$(pid); fusermount3 -u $mnt; while [ -e /proc/$p/exe ]; do sleep 0.2; done; } # a new mount waits for the old process
    : > $T/fuse-$label.log; mnt_up
    w="python3 $W/head/scripts/evidence/k274/timing_write.py"
    leaders=$(timeout 30 $W/head/efs-mgmt raft-status $seed 2>/dev/null | grep -m1 -o 'leaders .*' || true)
    [ -n "${ONLY:-}" ] && [ "$ONLY" != u ] || $w prepare $mnt/$label-u 0 $MIB
    [ -n "${ONLY:-}" ] && [ "$ONLY" != a ] || $w prepare $mnt/$label-a 0 $MIB
    [ -z "${COLD:-}" ] || { mnt_down; mnt_up; } # COLD=1: the rewriting mount has not written or read the files
    for shape in "u 16 rewrite-unaligned" "a 0 rewrite-aligned" "n 16 new-unaligned"; do
        set -- $shape
        [ -z "${ONLY:-}" ] || [ "$1" = "$ONLY" ] || continue # ONLY=u: the unaligned rewrite alone
        count() { grep -c "k274 get site=$1" $T/fuse-$label.log || true; } # probe.py builds only (COUNT=1)
        s0=$(count snap) l0=$(count load)
        echo "$label side=$side $3 $($w run $mnt/$label-$1 $2 $MIB)"
        [ -z "${COUNT:-}" ] || echo "$label $3 flush-data-reads=$(($(count snap) - s0)) load-reads=$(($(count load) - l0))"
        [ -z "${CHECK:-}" ] || { mnt_down; mnt_up; echo "$label $3 $($w check $mnt/$label-$1 0 $MIB)"; }
    done
    [ -n "${ONLY:-}" ] || echo "$label side=$side rand4k $($w rand $mnt/$label-a 0 $MIB)"
    if [ -z "${NOREAD:-}" ] && { [ -z "${ONLY:-}" ] || [ -n "${READ:-}" ]; }; then # a 10 GiB file written by this mount, read back through a new one
        $w prepare $mnt/$label-r 0 10240; mnt_down; mnt_up
        echo "$label side=$side read10g $($w read $mnt/$label-r 0 10240)"
    fi
    echo "$label load=$(cut -d' ' -f1 /proc/loadavg) $leaders errors=$(grep -c 'flush-fail\|I/O error\|report-stuck' $T/fuse-$label.log || true)"
    rm -f $mnt/$label-u $mnt/$label-a $mnt/$label-n $mnt/$label-r
    mnt_down ;;
esac
