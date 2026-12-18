#!/bin/bash
# `--ssh` program for the lane-2 cells: PROG HOST COMMAND... through onhost.sh (tracker hold checked on every command).
# Needs EFS_SESSION_ID (the id the hosts were checked out with).
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here" && cd "$(git rev-parse --git-common-dir)/.." && pwd)
exec "$root/.claude/coord-scripts/onhost.sh" "${EFS_SESSION_ID:?set EFS_SESSION_ID}" "$@"
