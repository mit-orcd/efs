#!/bin/bash
# One run_groups.sh call per group; save.sh then copies the finished run to the shared home.
# Usage: SHA=<sha9> chain-save.sh TAG GROUP... (environment as run_groups.sh). Ends with "TAG chain done" in runs.log.
set -u
TAG=$1; shift
W=/tmp/efs-stage2-work B=$HOME/efs-artifacts/stage2-followup-20261130
A=$B/$(hostname -s) J=$B/joined-${SHA:?}
for G in "$@"; do
  bash $W/run_groups.sh $SHA $G
  bash $W/save.sh $G
  ! grep -qs VIOLATION $A/$G.$SHA.ports || break
done
echo "$TAG chain done $(date '+%F %T')" >> $A/runs.log
