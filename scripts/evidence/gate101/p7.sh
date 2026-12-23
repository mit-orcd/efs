#!/bin/bash
# Part 7 of the 1.0.1 gate: one cell for each row of the 1.0.1 list, on a plain build. Host efs3 (VM: correctness cells).
# Each row's cell is its group in scripts/candidate_plan.tsv; a row without one is NOTRUN with the reason ("no cell").
# A placeholder group (K387C, K398C) fails by design until its cases land: it is reported as failed, not as passed.
# The mounted cells of K508, K501 and K465 with K518 are not groups yet (see the table); they are not run here.
# About 60 min in all (the freeze page's figure); --small: the group K289 (8 s solo on amd, the smallest real cell).
. "$(dirname "$0")/common.sh"
body() {
    gate_faults
    make -j16 all efsd efs-fuse efs-mgmt > $D/build.log 2>&1 || return 1
    local rows="K387:K387C K398:K398C K508:none K501:none K465+K518:none K485:none K482:none K511:none K497:none K470:none K484:none K502:none K473:none K489:none K491:none"
    [ "$SMALL" = 1 ] && rows="K289:K289"
    local anyfail=0 anynotrun=0 row name grp
    : > $D/rows.tsv
    for row in $rows; do
        name=${row%%:*}; grp=${row#*:}
        if [ "$grp" = none ]; then
            echo -e "$name\tNOTRUN\tno cell: no group in candidate_plan.tsv" >> $D/rows.tsv; anynotrun=1; continue
        fi
        if gate_group "$grp" "$D/$name"; then
            echo -e "$name\tpassed\t$grp" >> $D/rows.tsv
        else
            echo -e "$name\tfailed\t$grp" >> $D/rows.tsv; anyfail=1
        fi
    done
    cat $D/rows.tsv
    [ $anyfail -eq 0 ] || return 1
    [ $anynotrun -eq 0 ] || { echo "rows without a cell: see rows.tsv" > $D/notrun.txt; return 3; }
    return 0
}
gate_main p7 fcstor004 cluster 60 "1.0.1 gate part 7: one cell per row of the 1.0.1 list, plain builds" body "$@"
