#!/bin/bash
# Part 6b of the 1.0.1 gate: SIT row k22-snapshot-import-1gib (1 GiB, 1 rep), the second SIT row. Host fcstor004 (ORCD). Estimate unmeasured.
. "$(dirname "$0")/common.sh"
body() {
    gate_faults
    make -j16 EFS_FAULTS=1 -C "$T" efs-fuse efs-mgmt efs-bench tests/faults/efsd tests/faults/fullwait-client > $D/faults-build.log 2>&1 || return 1
    local cmds="$T/scripts/evidence/task-ey/controller/h/tcp-h15.cmds"
    if [ "$SMALL" = 1 ]; then head -1 "$cmds" > $D/row.cmds; else cut -f1-3 "$cmds" > $D/row.cmds; fi
    local rc=0
    grep -v '^k22-leader' $D/row.cmds > $D/row2.cmds
    bash "$T/scripts/evidence/x6/run_cmds.sh" "$T" "$FAULTS" "$D/sit2" si tcp "$D/row2.cmds" || rc=$?
    return $rc
}
gate_main p6b fcstor004 cluster 0 "1.0.1 gate part 6b: SIT row k22-snapshot-import-1gib (1 GiB)" body "$@"
