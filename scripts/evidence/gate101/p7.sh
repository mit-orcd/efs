#!/bin/bash
# Part 7 of the 1.0.1 gate: one cell per row of the 1.0.1 list. The rows and their commands are in part7-rows.tsv
# (read it: it says where each cell is, its red-before figure, and why a row is NOTRUN). This part runs only the rows
# whose cell is on the gate commit AND whose command line is complete. Every other row is NOTRUN with its reason.
# A NOTRUN never counts as a pass. Host fcstor004 (ORCD). Minutes: the one runnable row (K488) is about 9 runs of a
# live test; unmeasured.
. "$(dirname "$0")/common.sh"
body() {
    make -j16 all efsd efs-fuse efs-mgmt > $D/build.log 2>&1 || return 1
    local tbl="$T/scripts/evidence/gate101/part7-rows.tsv" rc=0 row status cmd nrun=0 nfail=0 nskip=0
    [ "$SMALL" = 1 ] && tbl=$D/rows-small.tsv && { head -1 "$T/scripts/evidence/gate101/part7-rows.tsv"; grep -P '^K488\t' "$T/scripts/evidence/gate101/part7-rows.tsv"; } > $tbl
    : > $D/rows.tsv
    tail -n +2 "$tbl" | while IFS=$'\t' read -r row status where cmd red mins reason; do
        if [ "$status" != devel ] || [ "$row" != K488 ]; then
            echo -e "$row\tNOTRUN\t$reason" >> $D/rows.tsv; continue
        fi
        ( cd "$T" && K106_META=1 K106_QUOTA=16G timeout 1800 python3 tests/test_k106_halt_fsync_live.py ) > $D/K488.out 2>&1
        local r=$?; local k=$(grep -c "^K106 halt fsync: " $D/K488.out); echo "COUNT K488: runs asked 1, ran 1, rc $r, ops lines $k"
        [ $r -eq 0 ] && echo -e "$row\tpassed\t(rc 0, 1 of 1 runs)" >> $D/rows.tsv || echo -e "$row\tfailed\t(rc $r)" >> $D/rows.tsv
    done
    cat $D/rows.tsv
    grep -q '	failed	' $D/rows.tsv && return 1
    grep -q '	NOTRUN	' $D/rows.tsv && { echo "rows NOTRUN: see rows.tsv (no complete cell on the gate commit)" > $D/notrun.txt; return 3; }
    return 0
}
gate_main p7 fcstor004 cluster 0 "1.0.1 gate part 7: one cell per 1.0.1 row (see part7-rows.tsv)" body "$@"
