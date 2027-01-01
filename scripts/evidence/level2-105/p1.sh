#!/bin/bash
# level2-105 copy of gate101/p1.sh (1.0.5.0, level 2 at the joined head): make test-all, group G (unit lists).
# Usage: p1.sh COMMIT HOST [--small]. No default host: the host is taken from the tracker by the gate.
# The body is unchanged from gate101 (judges and run layout shipped with it in scripts/evidence/gate101).
. "$(cd "$(dirname "$0")/../gate101" && pwd)/common.sh"
GATE_EXTRA=(p1_judge.py)
body() {
    make -j16 all efsd > $D/build.log 2>&1 || return 1
    export EFS_TRANSPORT=tcp   # the hosts have RDMA devices: a test that sets no transport would take RDMA
    echo "p1: transport tcp (EFS_TRANSPORT=$EFS_TRANSPORT)"
    # a numbered slot: mounts go under /tmp/efs/mounts (D117), with a short TMPDIR for the control sockets
    case $STORE in /data1/[0-9][0-9]/*)
        export TMPDIR=$(dirname $STORE)/t$RUNID EFS_MOUNT_ROOT=/tmp/efs/mounts/p$RUNID; mkdir -p $TMPDIR $EFS_MOUNT_ROOT;;
    esac
    if [ "$SMALL" = 1 ]; then
        python3 tests/test_make_test_recipe.py
        return
    fi
    # its exit status says nothing the judge does not read from summary.txt: 3 is any NOTRUN, K234's included
    EFS_TEST_JOBS=8 EFS_TEST_TARGET=test-all bash scripts/make_test_summary.sh || echo "make_test_summary rc $?"
    local rc=0
    python3 $D/p1_judge.py . $D > $D/judge.out 2>&1 || rc=$?
    cat $D/judge.out
    return $rc
}
# HOST: the second argument (COMMIT HOST [--small]); the default is the host the part was measured on
HOST_ARG=${2:?usage: p1.sh COMMIT HOST [--small]}; set -- "$1" "${@:3}"
gate_main p1 "$HOST_ARG" cluster 60 "1.0.5.0 level 2 part 1: make test-all, group G" body "$@"
