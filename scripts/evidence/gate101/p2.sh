#!/bin/bash
# Part 2 of the 1.0.1 gate: AddressSanitizer list (tests/sanitizer_check.sh asan). Host fcstor004 (ORCD).
# --small: three named entries (k171_progress k106_accept_starved k383_recovery_forward).
# About 10 min (the candidate groups' figure, SANA). --small: one entry, k171_progress, through EFS_SAN_ONLY.
. "$(dirname "$0")/common.sh"
body() {
    local rc=0
    if [ "$SMALL" = 1 ]; then
        EFS_SAN_ONLY="k171_progress k106_accept_starved k383_recovery_forward" EFS_SAN_JOBS=16 EFS_SAN_LOGDIR=$D/san-asan bash tests/sanitizer_check.sh asan > $D/asan.out 2>&1 || rc=$?
    else
        EFS_SAN_JOBS=16 EFS_SAN_LOGDIR=$D/san-asan bash tests/sanitizer_check.sh asan > $D/asan.out 2>&1 || rc=$?
    fi
    grep -h "^VERDICT" $D/asan.out | tail -1 | sed "s/^/COUNT p2: /"
    tail -1 $D/asan.out
    [ $rc -eq 3 ] && echo "the compiler cannot build or run an AddressSanitizer program on this host" > $D/notrun.txt
    return $rc
}
# HOST: the second argument (COMMIT HOST [--small]); the default is the host the part was measured on
case "${2:-}" in ""|--small) HOST_ARG=fcstor004;; *) HOST_ARG=$2; set -- "$1" "${@:3}";; esac
gate_main p2 "$HOST_ARG" cluster 10 "1.0.1 gate part 2: AddressSanitizer list" body "$@"
