#!/bin/bash
# gate_hooks faults|plain FILE...: each efs-fuse or efsd a part is about to start holds the fault hooks (faults) or
# none (plain); one line per binary; returns 1 on a missing file or a mismatch, so the part stops.
# tests/faults/efsd is a fault binary also inside a plain tree: an arm that starts it names it under faults.
# C is the commit id the binaries must carry (an arm of another commit: C=<its id> gate_hooks ...). With GATE_RELEASE
# set a binary without it (id=other) stops the part too; in a trial it is printed and allowed.
gate_hooks() {
    local want=$1 f mark has id bad=0; shift
    [ -n "${C:-}" ] || { echo "HOOKS no expected commit (C is empty)"; return 1; }   # grep '' matches every file
    case $want in faults|plain) ;; *) echo "HOOKS unknown claim $want"; return 1;; esac
    [ $# -gt 0 ] || { echo "HOOKS no binary named"; return 1; }
    for f in "$@"; do
        case ${f##*/} in efs-fuse) mark=test-create-retry;; efsd) mark=EFS_FAULT_CRASH;; *) echo "HOOKS unknown binary $f"; return 1;; esac
        [ -x "$f" ] || { echo "HOOKS missing $f"; bad=1; continue; }
        if grep -qa "$mark" "$f"; then has=yes; else has=no; fi
        # asked of the binary: the build directory, named by the part's commit, is inside every binary built in it
        case $("$f" --version 2>/dev/null) in "${f##*/} $C "*) id=$C;; *) id=other;; esac
        echo "BINARY $f id=$id faults=$has"
        [ $id != other ] || [ -z "${GATE_RELEASE:-}" ] || { echo "ID-MISMATCH $f does not carry $C in a release run"; bad=1; }
        case $want,$has in faults,yes|plain,no) ;; *) echo "HOOKS-MISMATCH $f has faults=$has in a $want arm"; bad=1;; esac
    done
    return $bad
}
# gate_tree_check DIR, the lines of 'git ls-tree -r COMMIT -- PATHS' on stdin: every listed file in DIR is the
# commit's. The id a binary reports is only what its build was told, so an edited tree would report a clean commit.
gate_tree_check() {
    local dir=$1 want paths got
    want=$(awk -F'\t' '{ split($1, m, " "); print m[3] " " $2 }')
    [ -n "$want" ] || { echo "TREE-MISMATCH $dir: no file list"; return 1; }
    paths=$(cut -d' ' -f2- <<<"$want")
    got=$(cd "$dir" && git hash-object --no-filters --stdin-paths <<<"$paths" 2>&1 | paste -d' ' - <(echo "$paths"))
    [ "$got" = "$want" ] || { echo "TREE-MISMATCH $dir"; diff <(echo "$want") <(echo "$got") | head -5; return 1; }
    echo "TREE $dir matches its commit ($(grep -c . <<<"$want") files)"
}
# called alone: C=<commit id> [GATE_RELEASE=<commit>] gate_hooks.sh faults|plain FILE...   or: gate_hooks.sh tree DIR < list
if [ "${BASH_SOURCE[0]:-}" = "$0" ]; then
    if [ "${1:-}" = tree ]; then gate_tree_check "$2"; else gate_hooks "$@"; fi
fi
