#!/bin/bash
# K122 "rdma whole" by comparison with 1.0.1 (fable's ruling, Dec 28; NOT in the plan until the tech lead says so):
# 50 pairs, 1.0.1 and the tested head, the order swapped in every second pair, of scripts/evidence/k122-tail/same_chunk_writers.py (local_95f118ec's, from
# 749e7de769) over RDMA on one mlx5 host held alone, judged by k122_judge.py from each run's log. Every run's
# directory is kept (about 40 MB each, 4 GB in all), so that its mount and server logs show the RDMA connections.
# Usage: p7k122.sh COMMIT [HOST]
. "$(dirname "$0")/common.sh"
. "$(dirname "$0")/old101.sh"
body() {
    [ -n "$RDMA_DEV" ] && [ -n "$RDMA_IP" ] || { echo "the tracker names no RDMA card for this host" > $D/notrun.txt; return 3; }
    old101 @BASE@ "@BINS@" || return 1
    # the runs serve on the card's address; the tested tree stays as its commit, so the head runs from a copy
    cp -a $T $D/head && mkdir -p $D/old/scripts/evidence/k122-tail $D/logs \
        && cp $T/scripts/evidence/k122-tail/same_chunk_writers.py $D/old/scripts/evidence/k122-tail/ || return 1
    local tree
    for tree in $D/old $D/head; do
        sed -i "s/^HOST = '127.0.0.1'\$/HOST = '$RDMA_IP'/" $tree/tests/k33_daemons.py
        grep -qx "HOST = '$RDMA_IP'" $tree/tests/k33_daemons.py || return 1
    done
    case $STORE in /data1/[0-9][0-9]/*) export EFS_MOUNT_ROOT=/tmp/efs/mounts/p$RUNID ;; *) export EFS_MOUNT_ROOT=$MROOT ;; esac
    mkdir -p $EFS_MOUNT_ROOT || return 1
    local i arm arms kept tcp=0
    for i in $(seq -w 1 50); do
        arms='base head'; [ $((10#$i % 2)) = 0 ] && arms='head base'
        for arm in $arms; do
            tree=$D/head; [ $arm = base ] && tree=$D/old
            (cd $tree && EFS_TRANSPORT=rdma EFS_RDMA_DEV=$RDMA_DEV K122_KEEP=1 PYTHONUNBUFFERED=1 timeout -k 30 600 \
                python3 scripts/evidence/k122-tail/same_chunk_writers.py 4 whole 0 --count 250 --check --max-call 1) \
                > $D/logs/$arm-$i.log 2>&1
            echo "RUN $arm-$i rc=$? $(grep -m1 '^longest call' $D/logs/$arm-$i.log)"
            kept=$(sed -n 's/^kept //p' $D/logs/$arm-$i.log | tail -1)
            [ -n "$kept" ] && grep -rq 'efs: RDMA counters' $kept || { echo "RUN $arm-$i: no RDMA connection in its logs"; tcp=1; }
        done
    done
    python3 $T/scripts/evidence/gate101/k122_judge.py $D/logs > $D/judge.out 2>&1
    local rc=$?
    cat $D/judge.out
    if [ $tcp = 1 ]; then echo "a run does not show RDMA: the comparison was not made" > $D/notrun.txt; return 3; fi
    [ $rc = 3 ] && head -1 $D/judge.out > $D/notrun.txt
    return $rc
}
case "${2:-}" in ""|--small) HOST_ARG=fstor007;; *) HOST_ARG=$2; set -- "$1" "${@:3}";; esac
eval "$(declare -f body | sed "s/@BASE@/$BASE/g; s,@BINS@,$BINS,g")"
gate_main p7k122 "$HOST_ARG" performance 90 "1.0.2 gate: K122 rdma whole, 50 pairs against 1.0.1" body "$@"
