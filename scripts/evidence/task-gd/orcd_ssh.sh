#!/bin/bash
# The coordinator's orcd wrapper (PROG HOST COMMAND, for a cluster description's "ssh") without the two shared-home
# .bashrc warnings, which qualify.py would otherwise read as command output. EFS_ORCD names another wrapper.
here=$(cd "$(dirname "$0")" && pwd)
orcd=${EFS_ORCD:-$(cd "$here" && cd "$(git rev-parse --git-common-dir)/.." && pwd)/.claude/coord-scripts/orcd}
"$orcd" "$@" 2> >(grep -v -e '\.bashrc: line [0-9]*: .*cargo/env: No such file or directory' >&2)
rc=$?
wait
exit $rc
