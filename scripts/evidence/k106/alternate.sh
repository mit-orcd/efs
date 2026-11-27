#!/bin/bash
# K106: the live series on two built trees, alternated in blocks of 10 so both meet the same host conditions.
# Usage: alternate.sh BASE FIX OUT   (both trees hold scripts/evidence/k106; K106_PORTS, K106_RUN_TIMEOUT as run_live.sh)
# Writes OUT/unfixed and OUT/fixed, resumes after a reboot, stops after a block if OUT.stop exists.
set -eu
R=$(dirname "$0")/run_live.sh
for n in 10 20 30; do
    "$R" "$1" "$3/unfixed" "$n"
    "$R" "$2" "$3/fixed" "$n"
    echo "BLOCK $n done"
    if [ -e "$3.stop" ]; then exit 0; fi
done
echo SERIES-DONE
