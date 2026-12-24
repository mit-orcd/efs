#!/bin/bash
# Part 10b of the 1.0.1 gate: the own-run batches, OT over TCP and OR over hardware RDMA (beyond the Dec 19 list:
# 1.0.1 changed what they try). --small: OT only is not possible (a batch is one group); it prints the plan instead.
# Usage: p10b.sh COMMIT [HOST] [--small]; GATE_SLOT on a host with numbered data slots (default host fstor007).
. "$(dirname "$0")/common.sh"
GATE_EXTRA=(p10_groups.py)

body() {
    [ -n "$RDMA_DEV" ] && [ -n "$RDMA_IP" ] || { echo "no RDMA device or address on this host" > $D/notrun.txt; return 3; }
    # candidate_run needs a plain tree with the test helpers and a fault tree, one libfuse each
    make -j16 all $(sed -n 's/^TEST_SPECIAL_BINS = //p' Makefile) > $D/build.log 2>&1 || return 1
    gate_faults || return 1
    make -j16 -C "$FAULTS" fault-gate-bins > $D/faults-build.log 2>&1 || return 1
    # the clean removed the special test helpers fault-gate-bins does not build (RH, RN need one)
    make -j16 -C "$FAULTS" EFS_FAULTS=1 $(sed -n 's/^TEST_SPECIAL_BINS = //p' Makefile) >> $D/faults-build.log 2>&1 || return 1
    gate_hooks faults $FAULTS/efs-fuse $FAULTS/efsd $FAULTS/tests/faults/efsd || return 1
    # short paths (control sockets are Unix sockets); a numbered slot mounts under /tmp/efs/mounts
    export TMPDIR=$(dirname $STORE)/t$RUNID; mkdir -p $TMPDIR
    case $STORE in /data1/[0-9][0-9]/*) export EFS_MOUNT_ROOT=/tmp/efs/mounts/p$RUNID; mkdir -p $EFS_MOUNT_ROOT;; esac
    local items=()
    if [ "$SMALL" = 1 ]; then
        python3 scripts/candidate_run.py --groups OT,OR --list; return 0
    else
        items=(--groups tcp:OT --groups rdma:OR)
    fi
    local rc=0
    python3 $D/p10_groups.py --src $T --faults $FAULTS --sha $C --dir $STORE/c --out $D --rdma-dev $RDMA_DEV --rdma-ip $RDMA_IP "${items[@]}" > $D/p10.out 2>&1 || rc=$?
    cat $D/p10.out
    [ $rc -eq 3 ] && grep -E '^ITEM .* NOTRUN ' $D/p10.out > $D/notrun.txt
    return $rc
}
case "${2:-}" in ""|--small) HOST_ARG=fstor007;; *) HOST_ARG=$2; set -- "$1" "${@:3}";; esac
gate_main p10b "$HOST_ARG" cluster 170 "1.0.1 gate part 10b: own-run batches OT (TCP) and OR (RDMA)" body "$@"
