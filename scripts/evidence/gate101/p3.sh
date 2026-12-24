#!/bin/bash
# Part 3 of the 1.0.1 gate: ThreadSanitizer list (tests/sanitizer_check.sh tsan). Host node9900 (x86, libtsan, RDMA host).
# --small: three named entries (k171_progress k106_accept_starved k383_recovery_forward).
# About 15 min (SANT). --small: one entry, k171_progress, through EFS_SAN_ONLY.
. "$(dirname "$0")/common.sh"
body() {
    local rc=0
    if [ "$SMALL" = 1 ]; then
        EFS_SAN_ONLY="k171_progress k106_accept_starved k383_recovery_forward" EFS_SAN_JOBS=16 EFS_SAN_LOGDIR=$D/san-tsan bash tests/sanitizer_check.sh tsan > $D/tsan.out 2>&1 || rc=$?
    else
        EFS_SAN_JOBS=16 EFS_SAN_LOGDIR=$D/san-tsan bash tests/sanitizer_check.sh tsan > $D/tsan.out 2>&1 || rc=$?
    fi
    grep -h "^VERDICT" $D/tsan.out | tail -1 | sed "s/^/COUNT p3: /"
    tail -1 $D/tsan.out
    [ $rc -eq 3 ] && echo "the compiler cannot build or run a ThreadSanitizer program on this host" > $D/notrun.txt
    return $rc
}
# HOST: the second argument (COMMIT HOST [--small]); the default is the host the part was measured on
case "${2:-}" in ""|--small) HOST_ARG=node9900;; *) HOST_ARG=$2; set -- "$1" "${@:3}";; esac
gate_main p3 "$HOST_ARG" cluster 15 "1.0.1 gate part 3: ThreadSanitizer list" body "$@"
