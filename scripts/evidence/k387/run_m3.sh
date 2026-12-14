#!/bin/bash
# K387 M3 proof: the capped restart, baseline (lines) against the member listener, alternating; then sixrev on the
# baseline. fcstor only. Usage: run_m3.sh RUN BASE_TREE LISTENER_TREE (both built with EFS_SERVER_MAX_CONNS=128,
# tests/faults/efsd made; restart_full.py taken from the script's own directory).
RUN=$1 BASE=$2 LST=$3
SCRIPT=$(cd "$(dirname "$0")" && pwd)/restart_full.py
# WINDOW=0 as `screen` set it in the recorded run: readings at 3, 10 and 30 s
export WINDOW=0 EFS_TRANSPORT=tcp LD_LIBRARY_PATH=$HOME/efs/libfuse/3.18.3/lib EFS_EVIDENCE_PORTS=21000-21099
restart() { # arm tree who mode n
    local d=/data1/01/$RUN/$1-$3-$4-$5
    mkdir -p "$d" "$2/scripts/evidence/k387" && cp "$SCRIPT" "$2/scripts/evidence/k387/"
    (cd "$2" && EFS_STORE_ROOT=$d TMPDIR=$d timeout 600 python3 scripts/evidence/k387/restart_full.py "$3" "$4" >"$d/test.out" 2>&1)
    echo "$1 $3 $4 $5 rc=$? rejoined=$(cat "$d"/efs-k387-restart-*/*.log "$d"/efs-k387-restart-*/*/*.log 2>/dev/null | grep -c 'Rejoined cluster') milestone=$(grep -c 'milestone:.*ejoined' "$d/test.out")"
}
for n in 1 2 3; do
    for who in follower leader; do
        restart base "$BASE" $who full $n
        restart lst "$LST" $who full $n
    done
done
for who in follower leader; do restart base "$BASE" $who empty 1; restart lst "$LST" $who empty 1; done
export K106_KEEP=1 EFS_MOUNT_ROOT=/tmp/efs/mounts/$RUN EFS_EVIDENCE_REUSE=1
mkdir -p "$EFS_MOUNT_ROOT"
for n in 1 2 3 4; do
    d=/data1/02/$RUN/sixrev-$n
    mkdir -p "$d"
    (cd "$BASE" && EFS_STORE_ROOT=$d TMPDIR=$d timeout 600 python3 tests/test_k106_sixrev.py sixcut >"$d/test.out" 2>&1)
    echo "sixrev $n rc=$? $(grep -E 'Error|PASS' "$d/test.out" | tail -1 | cut -c1-200)"
done
echo DONE
