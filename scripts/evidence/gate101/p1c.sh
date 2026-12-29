#!/bin/bash
# Part 1c of the 1.0.1 gate: the plain commands that node9901 cannot run, which part 1 left NOTRUN. Not in the fault
# tree: test_k249_close_slot_put.py and test_k252_mounted.py are in part 1b's 54 (run_fault_gate.py), and
# test_faults_env_ignored.py is 1b's plain control. Twenty-one items, each one line in p1c-summary.txt: eight plain commands,
# k136 (until three runs pass, at most ten; one item), the build script in a clone, the RDMA live test, and rdma_memcheck
# under the private valgrind 3.28.0 in $HOME/.local (that command only; a missing directory fails the item), and the nine
# RDMA rows that part 1 runs under TCP, over RDMA with the same command text. The part
# passes only if every item passes; the RESULT line gives "N of 21". Host fstor007 (ptrace_scope 0, RDMA devices).
. "$(dirname "$0")/common.sh"


body() {
    case $STORE in /data1/[0-9][0-9]/*) export EFS_MOUNT_ROOT=/tmp/efs/mounts/p$RUNID; mkdir -p $EFS_MOUNT_ROOT;; esac   # D117
    PLAIN=(
        "python3 tests/test_k236_cross_mount.py --recovery --unknown-outcome --idle-requests --fenced-resume --fenced-barrier"
        "python3 tests/test_readindex_pair.py"
        "python3 tests/test_host_outbox.py"
        "python3 tests/test_kv_key_prefix.py"
        "python3 tests/test_raft_ack_window.py"
        "python3 tests/test_stage_evict_lru.py"
        "python3 tests/test_sanitizer_gate.py"
        "python3 tests/test_k236_cross_mount.py --concurrent-shared-writes"   # needs ptrace_scope 0
    )
    VERBS=(
        "./tests/test_declaration_gate"
        "./tests/test_rdma_xprt"
        "./tests/test_rdma_segmented normal"
        "./tests/test_rdma_segmented interrupt"
        "./tests/test_rdma_segmented tcp-violation"
        "./tests/test_rdma_segmented deadline"
        "./tests/test_rdma_segmented burst"
        "./tests/test_rdma_segmented burst-asym"
        "./tests/test_rdma_segmented churn"
    )
    TOTAL=21
    # item_run TREE LABEL CMD PASSLINE: one command; its output in $D/LABEL.out; sets ITEM to PASS, FAIL or NOTRUN and
    # appends one line to p1c-summary.txt. With PASSLINE, rc 0 and that line make a PASS, whatever else the output says.
    # Without it, rc 0 is a PASS unless the output carries a NOTRUN mark. rc 77 is NOTRUN with the last output line.
    item_run() {
        local tree=$1 label=$2 cmd=$3 passline=$4 r=0 reason=""
        ( cd "$tree" && timeout 1500 $cmd ) > "$D/$label.out" 2>&1 || r=$?
        if [ $r -eq 77 ]; then
            ITEM=NOTRUN; reason=$(grep -v '^[[:space:]]*$' "$D/$label.out" | tail -1)
        elif [ $r -ne 0 ]; then
            ITEM=FAIL; reason="rc $r: $(grep -v '^[[:space:]]*$' "$D/$label.out" | tail -1)"
        elif [ -n "$passline" ]; then
            if grep -qF "$passline" "$D/$label.out"; then ITEM=PASS
        elif grep -qE '\bNOTRUN\b' "$D/$label.out"; then ITEM=NOTRUN; reason=$(grep -m1 -E '\bNOTRUN\b' "$D/$label.out")
        else ITEM=FAIL; reason="no '$passline' line"; fi
        elif grep -qE '\bNOTRUN\b' "$D/$label.out"; then
            ITEM=NOTRUN; reason=$(grep -m1 -E '\bNOTRUN\b' "$D/$label.out")
        else
            ITEM=PASS
        fi
        reason=$(printf '%s' "$reason" | tr -d '\r' | tr '\n' ' ' | cut -c1-220)
        echo "$label $ITEM $cmd | $reason" >> "$D/p1c-summary.txt"
    }

    : > "$D/p1c-summary.txt"
    local pass=0 fail=0 notrun="" i
    # one item counted once
    tally() { case $ITEM in PASS) pass=$((pass+1));; FAIL) fail=$((fail+1));; NOTRUN) notrun="${notrun}${notrun:+, }$1";; esac; }

    # the plain tree: every binary the plain commands use, the fault client included (test-bins lists it)
    make -j16 test-bins tests/test_declaration_gate tests/test_rdma_xprt tests/test_rdma_segmented > "$D/plain-build.log" 2>&1 || return 1
    type gate_build_check >/dev/null 2>&1 && { gate_build_check >> "$D/log.txt" 2>&1 || return 1; }
    for i in "${!PLAIN[@]}"; do
        item_run "$T" "plain-$i" "${PLAIN[$i]}" ""; tally "plain-$i"
    done
    # the RDMA rows: the device from the tracker, the transport not forced
    export EFS_RDMA_DEV=${RDMA_DEV:-mlx5_0}
    unset EFS_TRANSPORT
    for i in "${!VERBS[@]}"; do
        item_run "$T" "verbs-$i" "${VERBS[$i]}" ""; tally "verbs-$i"
    done
    unset EFS_RDMA_DEV
    # k136 removed parent: its trigger depends on timing, so it runs until three runs have reached the hold and passed,
    # at most ten runs. A run that did not reach the hold prints NOTRUN and is counted "not reached". Any FAIL fails the
    # part at once. Fewer than three passed in ten fails it too. One item in the count; the line is "k136: P passed, N not reached".
    local k136_pass=0 k136_nr=0 k
    for k in $(seq 1 10); do
        [ "$k136_pass" -ge 3 ] && break
        item_run "$T" "k136-$k" "python3 tests/test_k136_removed_parent.py" "K136 removed parent: PASS"
        case $ITEM in
            PASS) k136_pass=$((k136_pass+1));;
            NOTRUN) k136_nr=$((k136_nr+1));;
            *) echo "k136: FAIL at run $k (${k136_pass} passed, ${k136_nr} not reached); the part fails at once"; return 1;;
        esac
    done
    echo "k136: $k136_pass passed, $k136_nr not reached"
    if [ "$k136_pass" -ge 3 ]; then ITEM=PASS; else ITEM=NOTRUN; fi
    tally k136
    # the build script needs a .git: a clone of the bare repository at this commit
    rm -rf "$D/clone"
    if git clone -q "$HOME/orcd/scratch/efs/efs-src.git" "$D/clone" && ( cd "$D/clone" && git checkout -q "$(git -c user.name=gate101 -c user.email=gate101@localhost commit-tree "$REF" -m "tree of $C")" ); then
        item_run "$D/clone" efsbuild "python3 tests/test_efs_build.py" "PASS: efs-build.sh dry run"
    else
        ITEM=FAIL; echo "efsbuild FAIL clone of efs-src.git at $C failed" >> "$D/p1c-summary.txt"
    fi
    tally efsbuild
    # RDMA live test: its own PASS line (see docs/how-it-works/release-gate-101.md, part 1c)
    item_run "$T" rdma "python3 tests/test_qualify_rdma_live.py" "PASS test_qualify_rdma_live"; tally rdma
    # rdma_memcheck: the private valgrind 3.28.0 (fstor007, $HOME/.local) for this one command only. A missing
    # directory fails the item (it is not NOTRUN); a NOTRUN from the test itself is still a NOTRUN.
    local vg="$HOME/.local/valgrind-3.28.0"
    if [ -x "$vg/bin/valgrind" ] && [ -f "$vg/include/valgrind/memcheck.h" ]; then
        item_run "$T" rdmamemcheck "env PATH=$vg/bin:$PATH CPATH=$vg/include python3 tests/test_rdma_memcheck.py" ""; tally rdmamemcheck
    else
        ITEM=FAIL; echo "rdmamemcheck FAIL private valgrind missing under $vg (bin/valgrind or include/valgrind/memcheck.h)" >> "$D/p1c-summary.txt"; tally rdmamemcheck
    fi
    cat "$D/p1c-summary.txt"
    echo "p1c: $pass of $TOTAL passed; failed $fail; NOTRUN ${notrun:-none}" | tee -a "$D/p1c-summary.txt"
    if [ $fail -gt 0 ]; then return 1; fi
    if [ -n "$notrun" ]; then echo "NOTRUN $notrun ($pass of $TOTAL passed)" > "$D/notrun.txt"; return 3; fi
    [ $pass -eq $TOTAL ] || return 1
    return 0
}

case "${2:-}" in ""|--small) HOST_ARG=fstor007;; *) HOST_ARG=$2; set -- "$1" "${@:3}";; esac
gate_main p1c "$HOST_ARG" cluster 120 "1.0.1 gate part 1c: plain commands node9901 cannot run, plain tree" body "$1"
