#!/bin/bash
# Mac side: every host of one gate must run one head. Reads the BUILD lines each part wrote on its host
# (log.txt of the run) and stops when any host's binary does not carry the commit's build id.
# usage: compare-builds.sh COMMIT PART HOST [HOST...]
C=$1; PART=$2; shift 2
ORCD="${GATE_ORCD:-$(cd "$(git -C "$(dirname "$0")" rev-parse --git-common-dir)/.." && pwd)/.claude/coord-scripts/orcd}"
C12=${C:0:12}; bad=0
for h in "$@"; do
    out=$(timeout 60 "$ORCD" "$h" \
        "cat ~/orcd/scratch/efs/gate101/$C12/$PART/*/log.txt 2>/dev/null | grep -E '^BUILD|^BUILD-MISMATCH'" 2>&1)
    ours=$(echo "$out" | grep -E '^BUILD ' | grep -v ' tree=base$')   # tree=base is 1.0, built and checked with its own id
    if [ -z "$ours" ] || echo "$out" | grep -q 'BUILD-MISMATCH' || echo "$ours" | grep -qvE " id=$C12( |$)"; then
        echo "BUILD-MISMATCH host $h: no build line for $C12 (or a binary without it)"; bad=1
    else
        echo "$out" | grep -E '^BUILD ' | sort -u -k4,4 -k7 | sed "s/^/$h: /"
    fi
done
[ $bad -eq 0 ] && echo "COMPARE PASS: one head $C12 on $*" || { echo "COMPARE FAIL: stop"; exit 1; }
