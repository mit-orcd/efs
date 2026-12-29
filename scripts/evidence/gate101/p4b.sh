#!/bin/bash
# Part 4b of the release gate: the steps of qualify.py's gc-reclamation gate behind its two-mount suite (gc-put-barrier:
# qualify.py b_gc's second command, a cluster of its own). Run only after the one FAIL K587's ruling allows stopped the
# gate before them, on the same head: PASS here, or Q3T counts as NOTRUN. TCP. About 2 min plus the build.
# Usage: p4b.sh COMMIT [HOST]
. "$(dirname "$0")/common.sh"
body() {
    export EFS_TRANSPORT=tcp
    make -j16 all efsd efs-fuse efs-mgmt tests/faults/efsd > $D/build.log 2>&1 || return 1
    gate_hooks plain $T/efs-fuse $T/efsd || return 1
    case $STORE in /data1/[0-9][0-9]/*) export EFS_MOUNT_ROOT=/tmp/efs/mounts/p$RUNID ;; *) export EFS_MOUNT_ROOT=$MROOT ;; esac
    mkdir -p $EFS_MOUNT_ROOT $STORE/p3 $STORE/p4 || return 1
    timeout -k 30 1800 python3 tests/live/gc_reclamation.py --port 21830 --root $STORE/p3 --root $STORE/p4 \
        --put-barrier-fault > $D/put-barrier.out 2>&1
    local rc=$?
    tail -3 $D/put-barrier.out
    return $rc
}
case "${2:-}" in ""|--small) HOST_ARG=fcstor003;; *) HOST_ARG=$2; set -- "$1" "${@:3}";; esac
gate_main p4b "$HOST_ARG" cluster 5 "1.0.2 gate part 4b: gc-reclamation's PUT barrier step by itself" body "$@"
