#!/bin/bash
# Part 4 of the 1.0.1 gate: POSIX suites, three members, TCP (Q3T). Host fcstor003 (ORCD, mounts).
# About 79 min (the dry run's 4,746 s). --small: the qualify gate identity only.
. "$(dirname "$0")/common.sh"
body() {
    make -j16 all efsd efs-fuse efs-mgmt tests/faults/efsd > $D/build.log 2>&1 || return 1
    # the suites run on the plain tree; only ao-readdir and soak start the fault server
    gate_hooks plain $T/efs-fuse $T/efsd && gate_hooks faults $T/tests/faults/efsd || return 1
    case $STORE in /data1/[0-9][0-9]/*) export EFS_MOUNT_ROOT=/tmp/efs/mounts/p$RUNID; mkdir -p $EFS_MOUNT_ROOT;; esac   # D117
    local only=""
    [ "$SMALL" = 1 ] && only="--gates identity"
    local rc=0
    python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-3 --candidate $C \
        --private-port-base 18900 --port-base 18940 --work $STORE/q3t/w --out $STORE/q3t/o $only > $D/qualify.out 2>&1 || rc=$?
    tail -1 $D/qualify.out
    # --out is on the local store: the soak step keeps its members and mounts under it, and $D is NFS. Its evidence comes back here
    mkdir -p $D/q3t && tar -C $STORE/q3t --exclude=runtime -cf - o | tar -C $D/q3t -xf - || { [ $rc -eq 0 ] && rc=1; }
    gate_count_qualify "$D/q3t/o" || { [ $rc -eq 0 ] && rc=1; }
    [ $rc -eq 3 ] && echo "qualify returned NOTRUN: see $D/qualify.out" > $D/notrun.txt
    return $rc
}
# HOST: the second argument (COMMIT HOST [--small]); the default is the host the part was measured on
case "${2:-}" in ""|--small) HOST_ARG=fcstor003;; *) HOST_ARG=$2; set -- "$1" "${@:3}";; esac
# held alone: the soak step is NOTRUN beside any other efsd or make of this user
GATE_DEEPEST=/q3t/w/live/o/k269-getattr-reuse/run   # qualify.py: the longest TMPDIR of its live gates
gate_main p4 "$HOST_ARG" performance 79 "1.0.1 gate part 4: POSIX suites, three members, TCP (Q3T)" body "$@"
