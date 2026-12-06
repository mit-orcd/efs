#!/bin/bash
# Step 1: every shape, three fresh clusters, three shape orders. Run on the host from the tree root:
#   screen -dmS createstall env SCREENDIR=$HOME/.screen bash scripts/evidence/create-stall/step1.sh
# Output: $TMPDIR/step1-N.jsonl (one JSON line per shape). Ports: EFS_EVIDENCE_PORTS keeps members in 40100-40199.
set -u
export TMPDIR=${TMPDIR:-$HOME/efs-createstall-tmp} EFS_EVIDENCE_PORTS=${EFS_EVIDENCE_PORTS:-40100-40199}
cd "$(dirname "$0")/../../.."
S="${SECONDS_PER_SHAPE:-4}"
orders=("1x8:1 1x32:1 2x8:1 4x8:1 1x16:1 1x8:0 1x32:0 2x8:0 4x8:0 1x16:0"
        "4x8:1 2x8:1 1x32:1 1x8:1 1x16:1 4x8:0 2x8:0 1x32:0 1x8:0 1x16:0"
        "2x8:1 4x8:1 1x16:1 1x8:1 1x32:1 2x8:0 4x8:0 1x16:0 1x8:0 1x32:0")
for n in 1 2 3; do
  python3 scripts/evidence/create-stall/create_saturation.py --seconds "$S" ${orders[$((n-1))]} > "$TMPDIR/step1-$n.jsonl" 2> "$TMPDIR/step1-$n.err"
  echo "run $n rc=$?" >> "$TMPDIR/step1.done"
done
echo finished >> "$TMPDIR/step1.done"
