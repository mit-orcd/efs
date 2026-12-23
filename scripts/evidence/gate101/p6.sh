#!/bin/bash
# Part 6 of the 1.0.1 gate: member cells: the SIT pair (K22, K108, K109, K113: leader admission and 1 GiB snapshot import),
# the frozen cell (K106, 30 runs), the killed cell (K111, 2 x 60 rounds). Host efs1 (VM: correctness cells only).
# About 189 min for SIT, then 19 min (K106) and 28 min (K111): about 4 h 16 min in all. --small: the first SIT row only.
. "$(dirname "$0")/common.sh"
body() {
    gate_faults
    make -j16 EFS_FAULTS=1 -C "$T" efs-fuse efs-mgmt tests/faults/efsd tests/faults/fullwait-client > $D/faults-build.log 2>&1 || return 1
    if [ "$SMALL" = 1 ]; then
        head -1 "$T/scripts/evidence/task-ey/controller/h/tcp-h15.cmds" > $D/small.cmds
        bash "$T/scripts/evidence/x6/run_cmds.sh" "$T" "$FAULTS" "$D/sit-small" si tcp "$D/small.cmds"
        return $?
    fi
    local rc=0
    gate_group SIT "$D/sit" || rc=$?
    gate_group K106 "$D/k106" || rc=$?
    gate_group K111 "$D/k111" || rc=$?
    return $rc
}
gate_main p6 fcstor005 cluster 256 "1.0.1 gate part 6: member cells: SIT pair, frozen (K106), killed (K111)" body "$@"
