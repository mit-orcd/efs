#!/bin/bash
# Part 6c of the 1.0.1 gate: frozen member cell K106 (30 runs, group K106, wall_min 19). Host fcstor003 (ORCD). The truncate arm K106_TRUNC is not on devel (it is in claude/fix-k510's tests/test_k106_halt_fsync_live.py): not in this part yet.
. "$(dirname "$0")/common.sh"
body() {
    gate_faults
    make -j16 all efsd efs-fuse efs-mgmt > $D/build.log 2>&1 || return 1
    gate_group K106 "$D/k106"
}
gate_main p6c fcstor003 cluster 19 "1.0.1 gate part 6c: frozen member cell K106 (30 runs)" body "$@"
