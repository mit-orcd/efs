#!/bin/bash
# Part 8b of the 1.0.1 gate: owned by the C1b session (local_a5dcbd9c). This wrapper runs its gate.sh 9 from the
# claude/compat101-hosts branch, from the Mac. gate.sh takes the four holds itself and writes "RESULT p8b COMMIT ..." to
# result.txt; it does not release the holds: release them from the Mac after reading the result (the tracker's /api/release).
# Usage: p8b.sh COMMIT. gate.sh exit 0 means STARTED, not passed: the verdict is only the RESULT line in its result.txt
# (NOTRUN is written there, not returned). A missing gate.sh on the branch prints a NOTRUN RESULT line and exits 3.
set -u
C=${1:?usage: p8b.sh COMMIT}
REF=claude/compat101-hosts
ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
git -C "$ROOT" cat-file -e "$REF:scripts/evidence/compat101/gate.sh" 2>/dev/null || { echo "RESULT p8b ${C:0:12} NOTRUN gate.sh not on $REF"; exit 3; }
W=$(mktemp -d /private/tmp/claude-501/gate101-p8b.XXXXXX)
git -C "$ROOT" archive "$REF" scripts/evidence/compat101 | tar -x -C "$W"
bash "$W/scripts/evidence/compat101/gate.sh" 9 "$C"
