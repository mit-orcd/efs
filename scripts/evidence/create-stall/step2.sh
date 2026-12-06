#!/bin/bash
# Steps 2-3: shapes on a fresh cluster with a snapshot when no file completes for 2 s. Usage (on the host, tree root):
#   TMPDIR=/dev/shm/efs-createstall-tmp bash scripts/evidence/create-stall/step2.sh N "SHAPES" [extra args]
# Output: $TMPDIR/step2-N.jsonl, snapshots in $TMPDIR/snap-N/. Ports: 40100-40199 (EFS_EVIDENCE_PORTS).
set -u
export EFS_EVIDENCE_PORTS=${EFS_EVIDENCE_PORTS:-40100-40199}
cd "$(dirname "$0")/../../.."
n=$1; shapes=$2; shift 2
python3 scripts/evidence/create-stall/create_saturation.py --seconds "${SECONDS_PER_SHAPE:-8}" --snapshot "$TMPDIR/snap-$n" "$@" $shapes \
  > "$TMPDIR/step2-$n.jsonl" 2> "$TMPDIR/step2-$n.err"
echo "step2 $n rc=$?" >> "$TMPDIR/step2.done"
