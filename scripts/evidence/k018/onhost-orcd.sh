#!/bin/bash
# The orcd helper's argument shape (HOST CMD...), through onhost.sh with the session of EFS_SESSION_ID.
exec "$(cd "$(git rev-parse --git-common-dir)/.." && pwd)/.claude/coord-scripts/onhost.sh" "${EFS_SESSION_ID:?}" "$@"
