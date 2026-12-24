#!/bin/bash
# Part 1 of the 1.0.1 gate: make test-all, group G, on one head. Host node9901 (long runs; store on its data volume).
# About 30 min or more (the freeze page's figure). --small: one unit, tests/test_make_test_recipe.py, after the build.
. "$(dirname "$0")/common.sh"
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
    # its exit status says nothing the judge does not read: 3 is any NOTRUN, K234's rerun included
    EFS_TEST_JOBS=8 EFS_TEST_TARGET=test-all bash scripts/make_test_summary.sh || echo "make_test_summary rc $?"
    local rc=0
    python3 $D/p1_judge.py . $D > $D/judge.out 2>&1 || rc=$?
    cat $D/judge.out
    [ $rc -eq 3 ] && grep '^COUNT p1-notrun: ' $D/judge.out > $D/notrun.txt
    return $rc
}
# HOST: the second argument (COMMIT HOST [--small]); the default is the host the part was measured on
case "${2:-}" in ""|--small) HOST_ARG=node9901;; *) HOST_ARG=$2; set -- "$1" "${@:3}";; esac
gate_main p1 "$HOST_ARG" cluster 30 "1.0.1 gate part 1: make test-all, group G" body "$@"
