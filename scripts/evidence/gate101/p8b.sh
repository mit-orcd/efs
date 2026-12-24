#!/bin/bash
# Part 8b of the 1.0.1 gate: owned by the C1b session (local_a5dcbd9c). This wrapper runs COMMIT's own
# compat101/gate.sh 9 (and cell.py), from the Mac. gate.sh takes the four holds itself and writes "RESULT p8b COMMIT ..." to
# result.txt; it does not release the holds: release them from the Mac after reading the result (the tracker's /api/release).
# Usage: p8b.sh COMMIT. gate.sh exit 0 means STARTED, not passed: the verdict is only the RESULT line in its result.txt
# (NOTRUN is written there, not returned). A COMMIT without gate.sh prints a NOTRUN RESULT line and exits 3.
set -u
C=${1:?usage: p8b.sh COMMIT}
ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
full=$(git -C "$ROOT" rev-parse --verify "$C^{commit}") || exit 2
git -C "$ROOT" cat-file -e "$full:scripts/evidence/compat101/gate.sh" 2>/dev/null || { echo "RESULT p8b ${full:0:12} NOTRUN gate.sh not in the commit (rc 3, $(date +%H:%M))"; exit 3; }
W=$(mktemp -d /private/tmp/claude-501/gate101-p8b.XXXXXX)
git -C "$ROOT" archive "$full" scripts/evidence/compat101 scripts/evidence/gate101 | tar -x -C "$W"
CELL_REPO=$ROOT bash "$W/scripts/evidence/compat101/gate.sh" 9 "$full"
