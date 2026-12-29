#!/bin/bash
# Part 6a of the 1.0.1 gate: SIT row k22-leader-admission (3 reps), the first row of the SIT group. Host fcstor005 (ORCD). Estimate: about 2 min for 3 reps at the proof's 40 s each (group SIT wall_min 189 covers both rows; unmeasured at full size).
. "$(dirname "$0")/common.sh"
body() {
    export EFS_TRANSPORT=tcp   # 1.0.2: the part claims TCP only
    case $STORE in /data1/[0-9][0-9]/*) export EFS_MOUNT_ROOT=/tmp/efs/mounts/p$RUNID; mkdir -p $EFS_MOUNT_ROOT;; esac   # D117
    gate_faults || return 1
    make -j16 EFS_FAULTS=1 -C "$T" efs-fuse efs-mgmt tests/faults/efsd tests/faults/fullwait-client > $D/faults-build.log 2>&1 || return 1
    gate_hooks faults $T/efs-fuse $T/tests/faults/efsd || return 1
    local cmds="$T/scripts/evidence/task-ey/controller/h/tcp-h15.cmds"
    if [ "$SMALL" = 1 ]; then head -1 "$cmds" > $D/row.cmds; else cut -f1-3 "$cmds" > $D/row.cmds; fi
    local rc=0
    local rows=$D/row.cmds; grep -v '^k22-snapshot' $rows > $D/row1.cmds
    bash "$T/scripts/evidence/x6/run_cmds.sh" "$T" "$FAULTS" "$D/sit1" si tcp "$D/row1.cmds" || rc=$?
    gate_count_sit "$D/sit1/si" || { echo "a count is short: see COUNT lines" > $D/notrun.txt; [ $rc -eq 0 ] && rc=3; }
    return $rc
}
# HOST: the second argument (COMMIT HOST [--small]); the default is the host the part was measured on
GATE_DEEPEST=/tmp/efs-x6-k22-leader-admission-XXXXXX   # run_cmds.sh: TMPDIR of the cell
case "${2:-}" in ""|--small) HOST_ARG=fcstor005;; *) HOST_ARG=$2; set -- "$1" "${@:3}";; esac
gate_main p6a "$HOST_ARG" cluster 2 "1.0.1 gate part 6a: SIT row k22-leader-admission" body "$@"
