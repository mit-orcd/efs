#!/bin/bash
# Part 6e of the 1.0.1 gate: killed member cell K111 (group K111: two arms, 3 members and 5 members, 60 rounds each).
# Host fcstor004 (ORCD). Minutes: 5 MEASURED on devel 73b3bbaf1ece (17:28-17:33, passed).
# Counts (printed per arm, before the verdict): rounds asked (from the group's --rounds), rows printed, and rounds that
# reached the state: a put seen in flight (first_put_seen) and the member killed (t_kill_M) with the write ok. A short count
# (rows or reached below asked) is NOTRUN, never a pass. --small: the same two commands with --rounds 1.
. "$(dirname "$0")/common.sh"
body() {
    gate_faults
    make -j16 EFS_FAULTS=1 -C "$T" all efsd efs-fuse efs-mgmt tests/faults/efsd tests/faults/fullwait-client > $D/build.log 2>&1 || return 1
    if [ "$SMALL" = 1 ]; then
        local cmd; cmd=$(awk -F'\t' '$1=="K111"{print $8}' "$T/scripts/candidate_groups.tsv")
        local sdir=$STORE/k111-small-$RUNID; mkdir -p $sdir $D/k111
        cmd=${cmd//--rounds 60/--rounds 1}; cmd=${cmd//\{SRC\}/$T}; cmd=${cmd//\{DIR\}/$sdir}
        ( cd "$T" && bash -c "$cmd" ) > $D/k111/group.out 2>&1; local r=$?
        gate_count_k111 $D/k111/group.out 1 || { echo "a count is short: see COUNT lines" > $D/notrun.txt; return 3; }
        tail -2 $D/k111/group.out; return $r
    fi
    local rc=0 rounds
    gate_group K111 "$D/k111" || rc=$?
    rounds=$(awk -F'\t' '$1=="K111"{print $8}' "$T/scripts/candidate_groups.tsv" | grep -o -- '--rounds [0-9]*' | head -1 | awk '{print $2}')
    gate_count_k111 "$D/k111/group.out" "${rounds:-0}" || { echo "a count is short: see COUNT lines in group.out" > $D/notrun.txt; [ $rc -eq 0 ] && rc=3; }
    return $rc
}
gate_main p6e fcstor004 cluster 5 "1.0.1 gate part 6e: killed member cell K111 (3 and 5 members, 60 rounds each, counts per arm)" body "$@"
