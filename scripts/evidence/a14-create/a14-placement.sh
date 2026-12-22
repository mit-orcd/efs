#!/bin/bash
# Run: bash scripts/evidence/a14-create/a14-placement.sh BIN_DIR PLACEMENT MEMBER_ADDR.... Page: docs/status/2026-12/a14-lock-physical-empty-create-baseline.md.
set -euo pipefail
b=$1 placement=$2
shift 2
addrs=("$@")
for group in 0 2; do
 target=1
 if [[ $group == 2 && $placement == 1 ]]; then target=2; fi
 for i in {1..20}; do
  s=$("$b/efs-mgmt" raft-status "${addrs[0]}:28468")
  leader=$(sed -nE "s/^  leaders.* group$group=node([0-9]+).*/\1/p" <<< "$s")
  if [[ $leader == "$target" ]]; then break; fi
  if [[ $leader =~ ^[123]$ ]]; then
   "$b/efs-mgmt" raft-step-down "${addrs[leader-1]}:28468" "$group" "$target" || true
  fi
  sleep 1
 done
 test "$leader" = "$target"
done
for addr in "${addrs[@]}"; do "$b/efs-mgmt" raft-status "$addr:28468"; done
