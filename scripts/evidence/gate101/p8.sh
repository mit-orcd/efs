#!/bin/bash
# Part 8 of the 1.0.1 gate: 1.0 and 1.0.1 refuse each other and open each other's stores (the rehearsal, C1b / claude/compat101-rehearsal).
# Host fcstor003 (ORCD, mount-capable). About 30 min (the freeze page's figure). The rehearsal's own scripts are in compat101/ (build.sh, cell.py).
# The 1.0 tree d6c2a095ec2a must already be on the host (it is not in the shared source repository). --small: build the 1.0.1 tree only.
. "$(dirname "$0")/common.sh"
GATE_EXTRA=(compat101/build.sh)   # the rehearsal's script, shipped with the run (not in devel)
body() {
    local old=d6c2a095ec2a
    [ -d "$HOME/orcd/scratch/efs/$old-compat101" ] || { echo "the 1.0 tree $old-compat101 is not on this host" > $D/notrun.txt; return 3; }
    [ -d "$HOME/orcd/scratch/efs/$C-compat101" ] || cp -a "$T" "$HOME/orcd/scratch/efs/$C-compat101"
    mkdir -p $D/cells
    CELL_W=$D/cells CELL_SUF=compat101 CELL_NEW=$C bash $D/build.sh
    grep -h "make rc=" $D/cells/build-*.log
    if [ "$SMALL" = 1 ]; then
        ! grep -q "make rc=[1-9]" $D/cells/build-*.log
        return $?
    fi
    echo "the 1.0 and 1.0.1 cells (refusals, take-over, clean-up, images) are run by hand from cell.py; no single command yet" > $D/notrun.txt
    return 3
}
gate_main p8 fcstor003 cluster 30 "1.0.1 gate part 8: 1.0 and 1.0.1 refusals and opening (rehearsal)" body "$@"
