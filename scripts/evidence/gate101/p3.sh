#!/bin/bash
# Part 3 of the 1.0.1 gate: ThreadSanitizer list (tests/sanitizer_check.sh tsan). Host node9900 (x86, libtsan, RDMA host).
# --small: three named entries (k171_progress k106_accept_starved k383_recovery_forward).
# About 15 min (SANT). --small: one entry, k171_progress, through EFS_SAN_ONLY.
# The verdict is read per entry (p3_judge.py, shipped with the run): only tsan_tsd_destructor's toolchain NOTRUN is
# allowed, and the RESULT line names it.
. "$(dirname "$0")/common.sh"
GATE_EXTRA=(p3_judge.py)
body() {
    export EFS_TRANSPORT=tcp   # 1.0.2: the part claims TCP only
    local rc=0
    case $STORE in /data1/[0-9][0-9]/*) export EFS_MOUNT_ROOT=/tmp/efs/mounts/p$RUNID; mkdir -p $EFS_MOUNT_ROOT;; esac   # D117
    if [ "$SMALL" = 1 ]; then
        EFS_SAN_ONLY="k171_progress k106_accept_starved k383_recovery_forward" EFS_SAN_JOBS=16 EFS_SAN_LOGDIR=$D/san-tsan bash tests/sanitizer_check.sh tsan > $D/tsan.out 2>&1 || rc=$?
    else
        EFS_SAN_JOBS=16 EFS_SAN_LOGDIR=$D/san-tsan bash tests/sanitizer_check.sh tsan > $D/tsan.out 2>&1 || rc=$?
    fi
    grep -h "^VERDICT" $D/tsan.out | tail -1 | sed "s/^/COUNT p3: /"
    tail -1 $D/tsan.out
    if [ "$SMALL" != 1 ] && [ $rc -le 1 ]; then   # a full list that ran to its end: judged per entry
        rc=0; python3 $D/p3_judge.py $D/tsan.out $T tsan > $D/judge.out 2>&1 || rc=1
        cat $D/judge.out
        sed -n "s/^ALLOWED /allowed: /p" $D/judge.out > $D/allowed.txt
    fi
    [ $rc -eq 3 ] && echo "the compiler cannot build or run a ThreadSanitizer program on this host" > $D/notrun.txt
    return $rc
}
# HOST: the second argument (COMMIT HOST [--small]); the default is the host the part was measured on
case "${2:-}" in ""|--small) HOST_ARG=node9900;; *) HOST_ARG=$2; set -- "$1" "${@:3}";; esac
gate_main p3 "$HOST_ARG" cluster 15 "1.0.1 gate part 3: ThreadSanitizer list" body "$@"
