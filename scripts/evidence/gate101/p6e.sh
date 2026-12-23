#!/bin/bash
# Part 6e of the 1.0.1 gate: killed member cell K111 (group K111: 3 members, then 5 members, 60 rounds each). Host fcstor004 (ORCD).
# Minutes: 5 MEASURED on devel 73b3bbaf1ece (17:28-17:33, passed); the candidate plan said 28. --small: the same two commands with --rounds 1.
. "$(dirname "$0")/common.sh"
body() {
    gate_faults
    make -j16 EFS_FAULTS=1 -C "$T" all efsd efs-fuse efs-mgmt tests/faults/efsd tests/faults/fullwait-client > $D/build.log 2>&1 || return 1
    if [ "$SMALL" = 1 ]; then
        local cmd; cmd=$(awk -F'\t' '$1=="K111"{print $8}' "$T/scripts/candidate_groups.tsv")
        local sdir=$STORE/k111-small-$RUNID; mkdir -p $sdir $D/k111
        cmd=${cmd//--rounds 60/--rounds 1}; cmd=${cmd//\{SRC\}/$T}; cmd=${cmd//\{DIR\}/$sdir}
        ( cd "$T" && bash -c "$cmd" ) > $D/k111/small.out 2>&1; local r=$?
        ( cd "$sdir" && find . -type f \( -name '*.log' -o -name '*.out' -o -name '*.txt' -o -name '*.tsv' \) -exec cp --parents {} "$D/k111/" \; ) 2>/dev/null
        tail -2 $D/k111/small.out; return $r
    fi
    gate_group K111 "$D/k111"
}
gate_main p6e fcstor004 cluster 5 "1.0.1 gate part 6e: killed member cell K111 (3 and 5 members, 60 rounds each)" body "$@"
