#!/bin/bash
# Part 1b of the 1.0.1 gate: the part 1 NOTRUN lines that node9901 causes (no ptrace for strace, no LeakSanitizer
# attach, no EFS_FAULTS build), on fstor007 (ptrace_scope 0, RDMA devices). Thirteen items, each one line in
# p1b-summary.txt: eight plain commands, k136 (three runs, one item), the build script in a clone, the RDMA live test,
# and two in the fault tree. The part passes only if every item passes; the RESULT line says "N of 13".
# test_fault_linked is out: its one skip is by design in every tree (the fault library cannot show plain behaviour).
# test_faults_env_ignored is in, with its own line. cluster_stop, rdma_memcheck and fault_gate_list stay NOTRUN with
# the reasons their part 1 lines give. test_qualify_rdma_live prints its PASS line and, by its wording, a NOTRUN note;
# part 5 runs the RDMA POSIX suites.
# Two trees: plain (make test-bins, which builds the fault client's own objects) and fault (a copy of the plain tree,
# make fault-gate-bins alone), so the fault build never touches a plain binary.
. "$(dirname "$0")/common.sh"

PLAIN=(
    "python3 tests/test_k236_cross_mount.py --recovery --unknown-outcome --idle-requests --fenced-resume --fenced-barrier"
    "python3 tests/test_readindex_pair.py"
    "python3 tests/test_host_outbox.py"
    "python3 tests/test_kv_key_prefix.py"
    "python3 tests/test_raft_ack_window.py"
    "python3 tests/test_stage_evict_lru.py"
    "python3 tests/test_sanitizer_gate.py"
    "python3 tests/test_faults_env_ignored.py"
)
FAULT=(
    "python3 tests/test_k249_close_slot_put.py"
    "python3 tests/test_k252_mounted.py"
)
TOTAL=13

# item_run TREE LABEL CMD PASSLINE: one command; its output in $D/LABEL.out; sets ITEM to PASS, FAIL or NOTRUN and
# appends one line to p1b-summary.txt. With PASSLINE, rc 0 and that line make a PASS, whatever else the output says.
# Without it, rc 0 is a PASS unless the output carries a NOTRUN mark. rc 77 is NOTRUN with the last output line.
item_run() {
    local tree=$1 label=$2 cmd=$3 passline=$4 r=0 reason=""
    ( cd "$tree" && timeout 1500 $cmd ) > "$D/$label.out" 2>&1 || r=$?
    if [ $r -eq 77 ]; then
        ITEM=NOTRUN; reason=$(grep -v '^[[:space:]]*$' "$D/$label.out" | tail -1)
    elif [ $r -ne 0 ]; then
        ITEM=FAIL; reason="rc $r: $(grep -v '^[[:space:]]*$' "$D/$label.out" | tail -1)"
    elif [ -n "$passline" ]; then
        if grep -qF "$passline" "$D/$label.out"; then ITEM=PASS; else ITEM=FAIL; reason="no '$passline' line"; fi
    elif grep -qE '\bNOTRUN\b' "$D/$label.out"; then
        ITEM=NOTRUN; reason=$(grep -m1 -E '\bNOTRUN\b' "$D/$label.out")
    else
        ITEM=PASS
    fi
    reason=$(printf '%s' "$reason" | tr -d '\r' | tr '\n' ' ' | cut -c1-220)
    echo "$label $ITEM $cmd | $reason" >> "$D/p1b-summary.txt"
}

body() {
    : > "$D/p1b-summary.txt"
    local pass=0 fail=0 notrun="" i k
    # one item counted once: PASS, FAIL or NOTRUN label
    tally() { case $ITEM in PASS) pass=$((pass+1));; FAIL) fail=$((fail+1));; NOTRUN) notrun="${notrun}${notrun:+, }$1";; esac; }

    # the plain tree: every binary the plain commands use, the fault client included (test-bins lists it)
    make -j16 test-bins > "$D/plain-build.log" 2>&1 || return 1
    type gate_build_check >/dev/null 2>&1 && { gate_build_check >> "$D/log.txt" 2>&1 || return 1; }
    for i in "${!PLAIN[@]}"; do
        item_run "$T" "plain-$i" "${PLAIN[$i]}" ""; tally "plain-$i"
    done
    # k136 removed parent: three runs, each must reach the hold; a NOTRUN is not a pass. One item.
    local k136=PASS
    for k in 1 2 3; do
        item_run "$T" "k136-$k" "python3 tests/test_k136_removed_parent.py" "K136 removed parent: PASS"
        [ "$ITEM" = PASS ] || k136=$ITEM
    done
    ITEM=$k136; tally k136
    # the build script needs a .git: a clone of the bare repository at this commit
    rm -rf "$D/clone"
    if git clone -q "$HOME/orcd/scratch/efs/efs-src.git" "$D/clone" && ( cd "$D/clone" && git checkout -q "$C" ); then
        item_run "$D/clone" efsbuild "python3 tests/test_efs_build.py" "PASS: efs-build.sh dry run"
    else
        ITEM=FAIL; echo "efsbuild FAIL clone of efs-src.git at $C failed" >> "$D/p1b-summary.txt"
    fi
    tally efsbuild
    # RDMA live test: its own PASS line (its wording carries a NOTRUN note on RDMA hosts)
    item_run "$T" rdma "python3 tests/test_qualify_rdma_live.py" "PASS test_qualify_rdma_live"; tally rdma
    # the fault tree: a copy, so the EFS_FAULTS build never replaces a plain binary
    rm -rf "$D/fault"; cp -a "$T" "$D/fault" || return 1
    ( cd "$D/fault" && make fault-gate-bins ) > "$D/fault-build.log" 2>&1 || return 1
    for i in "${!FAULT[@]}"; do
        item_run "$D/fault" "fault-$i" "${FAULT[$i]}" ""; tally "fault-$i"
    done
    cat "$D/p1b-summary.txt"
    echo "p1b: $pass of $TOTAL passed; failed $fail; NOTRUN ${notrun:-none}" | tee -a "$D/p1b-summary.txt"
    if [ $fail -gt 0 ]; then return 1; fi
    if [ -n "$notrun" ]; then echo "NOTRUN $notrun ($pass of $TOTAL passed)" > "$D/notrun.txt"; return 3; fi
    [ $pass -eq $TOTAL ] || return 1
    return 0
}

case "${2:-}" in ""|--small) HOST_ARG=fstor007;; *) HOST_ARG=$2; set -- "$1" "${@:3}";; esac
gate_main p1b "$HOST_ARG" cluster 120 "1.0.1 gate part 1b: the part 1 NOTRUN lines node9901 causes, plain and fault trees" body "$1"
