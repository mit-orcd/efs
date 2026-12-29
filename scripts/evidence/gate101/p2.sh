#!/bin/bash
# Part 2 of the 1.0.1 gate: AddressSanitizer list (tests/sanitizer_check.sh asan). Host fcstor004 (ORCD).
# --small: three named entries (k171_progress k106_accept_starved k383_recovery_forward).
# About 10 min (the candidate groups' figure, SANA). --small: one entry, k171_progress, through EFS_SAN_ONLY.
# A full list with a red is judged per entry (p3_judge.py, shipped with the run): only k106_accept_starved's named red
# K538 is allowed, never counted as passed, and the RESULT line says how many.
. "$(dirname "$0")/common.sh"
GATE_EXTRA=(p3_judge.py)
body() {
    export EFS_TRANSPORT=tcp   # 1.0.2: the part claims TCP only
    local rc=0
    case $STORE in /data1/[0-9][0-9]/*) export EFS_MOUNT_ROOT=/tmp/efs/mounts/p$RUNID; mkdir -p $EFS_MOUNT_ROOT;; esac   # D117
    if [ "$SMALL" = 1 ]; then
        EFS_SAN_ONLY="k171_progress k106_accept_starved k383_recovery_forward" EFS_SAN_JOBS=16 EFS_SAN_LOGDIR=$D/san-asan bash tests/sanitizer_check.sh asan > $D/asan.out 2>&1 || rc=$?
    else
        EFS_SAN_JOBS=16 EFS_SAN_LOGDIR=$D/san-asan bash tests/sanitizer_check.sh asan > $D/asan.out 2>&1 || rc=$?
    fi
    grep -h "^VERDICT" $D/asan.out | tail -1 | sed "s/^/COUNT p2: /"
    tail -1 $D/asan.out
    if [ "$SMALL" != 1 ] && [ $rc -eq 1 ]; then
        rc=0; python3 $D/p3_judge.py $D/asan.out $T asan > $D/judge.out 2>&1 || rc=1
        cat $D/judge.out
        sed -n "s/^ALLOWED /allowed: /p" $D/judge.out > $D/allowed.txt
    fi
    [ $rc -eq 3 ] && echo "the compiler cannot build or run an AddressSanitizer program on this host" > $D/notrun.txt
    return $rc
}
# HOST: the second argument (COMMIT HOST [--small]); the default is the host the part was measured on
case "${2:-}" in ""|--small) HOST_ARG=fcstor004;; *) HOST_ARG=$2; set -- "$1" "${@:3}";; esac
gate_main p2 "$HOST_ARG" cluster 10 "1.0.1 gate part 2: AddressSanitizer list" body "$@"
