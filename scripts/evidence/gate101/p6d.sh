#!/bin/bash
# Part 6d of the 1.0.1 gate: K109 stalled-member clean unmount, four forms (from K497's cells2.sh on claude/k497-landing):
#   --runs 3 --refused 1 ; --park --runs 1 ; --sigstop --runs 1 ; --silent2   (each with --keep; stores under $STORE)
# Host fcstor006 (ORCD). Minutes: UNMEASURED (a full run is not yet timed). --small: the first form with --runs 1 --refused 1,
# to find whether the assertion "node 3 never answered a fence with an error" can hold with one run at all.
. "$(dirname "$0")/common.sh"
body() {
    gate_faults
    make -j16 EFS_FAULTS=1 -C "$T" all efsd efs-fuse efs-mgmt tests/faults/efsd tests/faults/fullwait-client > $D/build.log 2>&1 || return 1
    local rc=0 n=0 form tag
    if [ "$SMALL" = 1 ]; then forms=("--runs 2 --refused 1"); else forms=("--runs 3 --refused 1" "--park --runs 1" "--sigstop --runs 1" "--silent2"); fi
    mkdir -p $D/k109
    for form in "${forms[@]}"; do
        n=$((n+1)); tag="form$n"
        local sdir=$STORE/k109-$tag-$RUNID; mkdir -p $sdir/tmp
        ( cd "$T" && EFS_STORE_ROOT=$sdir TMPDIR=$sdir/tmp EFS_EVIDENCE_PORTS=19760-19799 timeout 600 python3 -u tests/live/k109_stalled_member_unmount.py $form --keep ) > $D/k109/$tag.out 2>&1
        local r=$?; echo "k109 [$form] rc=$r"; tail -1 $D/k109/$tag.out | cut -c1-160
        [ $r -eq 0 ] || rc=1
        ( cd "$sdir" && find . -type f \( -name '*.log' -o -name '*.out' -o -name '*.txt' \) -exec cp --parents {} "$D/k109/$tag-logs/" \; ) 2>/dev/null
    done
    return $rc
}
gate_main p6d fcstor006 cluster 0 "1.0.1 gate part 6d: K109 stalled-member clean unmount (four forms, from K497 cells2.sh)" body "$@"
