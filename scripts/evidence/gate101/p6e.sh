#!/bin/bash
# Part 6e of the 1.0.1 gate: killed member cell K111 (group K111, wall_min 28, two runs: 3 members and 5 members). Host fcstor003 (ORCD) is taken by 6c; this runs on fcstor004 when 6b is done. Estimate 28 min.
. "$(dirname "$0")/common.sh"
body() {
    gate_faults
    make -j16 EFS_FAULTS=1 -C "$T" all efsd efs-fuse efs-mgmt tests/faults/efsd tests/faults/fullwait-client > $D/build.log 2>&1 || return 1
    gate_group K111 "$D/k111"
}
gate_main p6e fcstor004 cluster 28 "1.0.1 gate part 6e: killed member cell K111 (two runs)" body "$@"
