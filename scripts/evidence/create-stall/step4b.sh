#!/bin/bash
# Step 4b: the five-shape sequence of step 2 at quota 1G and 4G, alternating, fresh cluster each. On the host, tree root:
#   TMPDIR=/dev/shm/efs-createstall-tmp bash scripts/evidence/create-stall/step4b.sh "41 1G" "42 4G" ...
set -u
cd "$(dirname "$0")/../../.."
rm -f "$TMPDIR/step2.done"
export SECONDS_PER_SHAPE=8
for spec in "$@"; do set -- $spec; bash scripts/evidence/create-stall/step2.sh $1 "4x8:1 2x8:1 1x32:1 1x8:1 1x16:1" --quota $2; done
cat "$TMPDIR/step2.done"
