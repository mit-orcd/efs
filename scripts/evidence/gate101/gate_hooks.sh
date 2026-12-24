#!/bin/bash
# gate_hooks faults|plain FILE...: each efs-fuse or efsd a part is about to start holds the fault hooks (faults) or
# none (plain); one line per binary; returns 1 on a missing file or a mismatch, so the part stops.
# tests/faults/efsd is a fault binary also inside a plain tree: an arm that starts it names it under faults.
gate_hooks() {
    local want=$1 f mark has id bad=0; shift
    case $want in faults|plain) ;; *) echo "HOOKS unknown claim $want"; return 1;; esac
    [ $# -gt 0 ] || { echo "HOOKS no binary named"; return 1; }
    for f in "$@"; do
        case ${f##*/} in efs-fuse) mark=test-create-retry;; efsd) mark=EFS_FAULT_CRASH;; *) echo "HOOKS unknown binary $f"; return 1;; esac
        [ -x "$f" ] || { echo "HOOKS missing $f"; bad=1; continue; }
        if grep -qa "$mark" "$f"; then has=yes; else has=no; fi
        if grep -qa "$C" "$f"; then id=$C; else id=other; fi
        echo "BINARY $f id=$id faults=$has"
        case $want,$has in faults,yes|plain,no) ;; *) echo "HOOKS-MISMATCH $f has faults=$has in a $want arm"; bad=1;; esac
    done
    return $bad
}
# called alone: gate_hooks.sh faults|plain FILE...   (C: the commit id to name in the lines; optional)
if [ "${BASH_SOURCE[0]:-}" = "$0" ]; then C=${C:-unnamed}; gate_hooks "$@"; fi
