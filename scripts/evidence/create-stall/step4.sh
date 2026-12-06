#!/bin/bash
# Step 4: the same single shape at 1G, 4G quota (and no-write shape), three fresh clusters each. On the host, tree root:
#   TMPDIR=/dev/shm/efs-createstall-tmp bash scripts/evidence/create-stall/step4.sh
set -u
cd "$(dirname "$0")/../../.."
rm -f "$TMPDIR/step2.done"
export SECONDS_PER_SHAPE=12
for n in 11 12 13; do bash scripts/evidence/create-stall/step2.sh $n "1x8:1" --quota 1G; done
for n in 21 22 23; do bash scripts/evidence/create-stall/step2.sh $n "1x8:1" --quota 4G; done
SECONDS_PER_SHAPE=30 bash scripts/evidence/create-stall/step2.sh 31 "4x8:0" --quota 1G
cat "$TMPDIR/step2.done"
