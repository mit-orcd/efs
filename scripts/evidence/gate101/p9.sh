#!/bin/bash
# Part 9 of the 1.0.1 gate: K475's take-over on distinct hosts with hardware RDMA (scripts/evidence/k475/takeover.sh).
# NOT RUNNABLE YET: takeover.sh is not on devel; its rework is on a branch that local_78b6f7e6 has not yet made.
# Until it is on a branch, this stub prints a NOTRUN RESULT line and exits 3 (the collector reads NOTRUN as not passed).
# When takeover.sh exists, call it here with the commit: takeover.sh COMMIT.
set -u
C=${1:?usage: p9.sh COMMIT}
ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
if [ ! -f "$ROOT/scripts/evidence/k475/takeover.sh" ]; then
  echo "RESULT p9 ${C:0:12} NOTRUN takeover.sh not on devel yet (K475 rework)"
  exit 3
fi
exec bash "$ROOT/scripts/evidence/k475/takeover.sh" "$C"
