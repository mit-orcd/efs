#!/bin/bash
# usage: launch.sh SHA   job.sh on fstor007, in screen k598-55d4e71a. Takes the hold first; removes nothing.
# Read the run's results file, then release fstor007.
cd "$(dirname "$0")"
CO=/Users/mike/git/efs/.claude/coord-scripts
sha=$(git rev-parse --verify "$1^{commit}") || exit 1
base=$(git rev-parse b3fb1bda84^{commit}) red=$(git rev-parse 1f4505d6e8^{commit})
h=fstor007 R=/data1/efs/runs/k598-55d4e71a-${sha:0:10}
"$CO/checkout.sh" "${CLAUDE_CODE_HOST_SESSION_ID:0:14}" "K598 1.0.2 put copy" "K598 units, sanitizers, mounted RDMA/TCP ${sha:0:10}" $h cluster || exit 1
"$CO/send-src.sh" $sha && "$CO/send-src.sh" $base && "$CO/send-src.sh" $red && "$CO/orcd" $h "findmnt /data1 >/dev/null && mkdir $R && cat > $R/job.sh && screen -dmS k598-55d4e71a bash -c 'R=$R bash $R/job.sh $sha $base $red > $R/results 2>&1'" < job.sh ||
  { curl -sS -H 'Content-Type: application/json' -d "{\"session_id\":\"${CLAUDE_CODE_HOST_SESSION_ID:0:14}\",\"host\":\"$h\"}" http://127.0.0.1:8765/api/release; exit 1; }
echo "started on $h: $R"
