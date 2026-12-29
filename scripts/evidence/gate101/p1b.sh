#!/bin/bash
# Part 1b of the 1.0.1 gate: G part 2 as docs/testing/test-plan.md (lines 248-252) defines it. scripts/run_fault_gate.py
# builds a private fault tree (make fault-gate-bins) and a plain one, runs the 54 fault-tree commands and the plain control
# (test_faults_env_ignored.py): 55 lines, each PASS, FAIL or NOTRUN, in the run's log. Exit 1 on a red, 3 on a NOTRUN.
# Nothing is listed here: the list is the script's. Trees and per-command logs stay in the run's work directory.
# Run from the gate's source tree (body runs in $T). Stores and mounts are fresh children of the host's roots.
. "$(dirname "$0")/common.sh"

# p1b_tree FULL B64 FILE: the tree id that commit FULL names, only if the object the runner sent is that commit
p1b_tree() {
    printf %s "$2" | base64 -d > "$3" && [ "$(git hash-object -t commit "$3")" = "$1" ] && sed -n '1s/^tree //p' "$3"
}
body() {
    export EFS_TRANSPORT=tcp   # 1.0.2: the part claims TCP only
    local src full tree rc=0 start secs
    src="$HOME/orcd/scratch/efs/efs-src.git"
    # REF is a tree, so its archive has no pax comment: add the tested commit's, which run_fault_gate.py checks and
    # stamps into the builds; the tree check below compares the built files with REF
    full=$FULL
    tree=$(p1b_tree "$full" "$COMMIT_OBJ" "$D/commit.obj") && [ -n "$tree" ] || { echo "1b: the commit object sent is not $full"; return 1; }
    git -C "$src" -c core.quotepath=false ls-tree -r "$tree" -- Makefile include src deps tests scripts | gate_tree_check "$T" || return 1
    git -C "$src" archive --format=tar "$tree" > "$D/tree.tar" || return 1
    python3 -c 'import sys,tarfile
s=tarfile.open(sys.argv[1])
with tarfile.open(sys.argv[2],"w",format=tarfile.PAX_FORMAT,pax_headers={"comment":sys.argv[3]}) as d:
    for m in s: d.addfile(m, s.extractfile(m) if m.isfile() else None)' "$D/tree.tar" "$D/src.tar" "$full" || return 1
    start=$(date +%s)
    # fresh children only: the run directory under the store, the mount beside the mount root, the work dir on the store
    # one name for both: run_fault_gate.py refuses a mount directory not named as the run directory; the run id keeps a
    # leftover of an earlier run from refusing this one
    local name="fgrun-${C:0:6}-$RUNID" runfresh mountfresh
    runfresh="$STORE/$name" mountfresh="$(dirname "$MROOT")/$name"
    python3 scripts/run_fault_gate.py --archive "$D/src.tar" --commit "$full" \
        --run-dir "$runfresh" --mount-dir "$mountfresh" --work-dir "$STORE/fgwork" --jobs 8 \
        > "$D/p1b-run.out" 2>&1 || rc=$?
    secs=$(( $(date +%s) - start ))
    rmdir "$mountfresh" 2>/dev/null || true   # its own directory, only when empty
    # the runner built its own fault tree; what it started must have held the hooks (its plain tree starts nothing)
    gate_hooks faults $STORE/fgwork/fault/efs-fuse $STORE/fgwork/fault/efsd $STORE/fgwork/fault/tests/faults/efsd || return 1
    git -C "$src" -c core.quotepath=false ls-tree -r "$REF" -- Makefile include src deps tests scripts | gate_tree_check $STORE/fgwork/fault || return 1
    echo "p1b WALL ${secs}s (run_fault_gate.py rc $rc)"
    grep -E '^(PASS|FAIL|NOTRUN|TOTAL) ' "$D/p1b-run.out" > "$D/p1b-lines.txt" || true
    echo "p1b lines: $(grep -c -E '^(PASS|FAIL|NOTRUN) ' "$D/p1b-lines.txt") commands printed; $(tail -1 "$D/p1b-lines.txt")"
    case $rc in
        0) return 0 ;;
        3) grep -E '^NOTRUN ' "$D/p1b-lines.txt" > "$D/notrun.txt"; return 3 ;;
        *) return 1 ;;
    esac
}

case "${2:-}" in ""|--small) HOST_ARG=fstor007;; *) HOST_ARG=$2; set -- "$1" "${@:3}";; esac
gate_main p1b "$HOST_ARG" cluster 240 "1.0.1 gate part 1b: G part 2, run_fault_gate.py (54 fault-tree commands and the plain control)" body "$1"
