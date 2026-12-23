#!/bin/bash
# Part 6d of the 1.0.1 gate: K109 stalled-member clean unmount (tests/live/k109_stalled_member_unmount.py, 3 private fault-build efsd on 127.0.0.1). Host fcstor005 (ORCD). No candidate group exists for K109 on devel: the command is the live test itself. Estimate unmeasured.
. "$(dirname "$0")/common.sh"
body() {
    gate_faults
    make -j16 EFS_FAULTS=1 -C "$T" all efsd efs-fuse efs-mgmt tests/faults/efsd tests/faults/fullwait-client > $D/build.log 2>&1 || return 1
    local runs=10; [ "$SMALL" = 1 ] && runs=1
    ( cd "$T" && python3 tests/live/k109_stalled_member_unmount.py --runs $runs ) > $D/k109.out 2>&1; local rc=$?
    tail -2 $D/k109.out
    return $rc
}
gate_main p6d fcstor006 cluster 0 "1.0.1 gate part 6d: K109 stalled-member clean unmount (live test)" body "$@"
