#!/bin/bash
# One chain for a timed run: take the hold, run, release. Run from the Mac.
# usage: held_run.sh SESSION_ID HOST 'remote command that returns only when the run has ended'
set -eo pipefail
C=/Users/mike/git/efs/.claude/coord-scripts
[ $# -eq 3 ] || { echo "usage: held_run.sh SESSION_ID HOST COMMAND" >&2; exit 2; }
"$C/checkout.sh" "$1" "timed run" "$3" "$2" profiling
# Only after the hold is ours: a refused checkout releases nothing.
trap 'curl -sS -m10 -H "Content-Type: application/json" -d "{\"session_id\":\"$1\",\"host\":\"$2\"}" http://127.0.0.1:8765/api/release' EXIT
"$C/orcd" "$2" "$3"
