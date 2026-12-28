#!/bin/bash
# Part 6c of the 1.0.1 gate: frozen member cell K106 (group K106, 30 runs) with the truncate arm (K106_TRUNC=1, tests-only
# commit 7f6873d93 on this branch, from claude/fix-k510). Host fcstor003 (ORCD). Minutes: 18 MEASURED on devel 73b3bbaf1ece (17:40-17:58, 30 runs, passed); the candidate plan said 19 and the group without the arm's
# --small: one run of the same test (the 30-run group is the full form).
. "$(dirname "$0")/common.sh"
body() {
    export EFS_TRANSPORT=tcp   # 1.0.2: the part claims TCP only
    case $STORE in /data1/[0-9][0-9]/*) export EFS_MOUNT_ROOT=/tmp/efs/mounts/p$RUNID; mkdir -p $EFS_MOUNT_ROOT;; esac   # D117
    gate_faults || return 1
    make -j16 EFS_FAULTS=1 -C "$T" all efsd efs-fuse efs-mgmt tests/faults/efsd tests/faults/fullwait-client > $D/build.log 2>&1 || return 1
    gate_hooks faults $T/efs-fuse $T/efsd $T/tests/faults/efsd || return 1
    export K106_TRUNC=1 K106_QUOTA=16G
    if [ "$SMALL" = 1 ]; then
        ( cd "$T" && python3 tests/test_k106_halt_fsync_live.py ) > $D/k106-small.out 2>&1
        local r=$?; tail -2 $D/k106-small.out; return $r
    fi
    local grc=0; gate_group K106 "$D/k106" || grc=$?
    gate_count_k106 "$D/k106/group.out" 30 || { [ $grc -eq 0 ] && grc=3; }
    return $grc
}
# HOST: the second argument (COMMIT HOST [--small]); the default is the host the part was measured on
case "${2:-}" in ""|--small) HOST_ARG=fcstor003;; *) HOST_ARG=$2; set -- "$1" "${@:3}";; esac
gate_main p6c "$HOST_ARG" cluster 18 "1.0.1 gate part 6c: frozen member cell K106 with truncate arm (30 runs)" body "$@"
