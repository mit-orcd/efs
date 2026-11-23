#!/bin/bash
# K157: alternate the K row's reproducer between two trees on one host.
# usage: alternate.sh ARTIFACT_DIR RUNS TREE_A:SHA_A TREE_B:SHA_B [PORT_BASE]
# Each TREE is a built source tree (make all efsd tests/faults/efsd). One run = lock_watch.py plus
# python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-6 --gates d4-progress,posix-durability.
# Text logs and verdict lines are kept in ARTIFACT_DIR (outside Git); the run's stores are deleted.
A=$1 RUNS=$2 PB=${5:-31740}
mkdir -p "$A"
for i in $(seq 1 "$RUNS"); do
  for spec in "$3" "$4"; do
    tree=${spec%%:*} sha=${spec##*:} name=$(basename "$tree")-$i
    W=$(mktemp -d /tmp/efs-k157-run.XXXXXX)
    ( cd "$tree" && python3 scripts/evidence/k157/lock_watch.py "$W/work" "$A/$name-watch.log" ) 2>"$A/$name-watch.err" &
    wp=$!
    ( cd "$tree" && s=$(date +%s) && python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-6 \
        --candidate "$sha" --work "$W/work" --out "$W/out" --port-base "$PB" --private-port-base $((PB+100)) \
        --gates d4-progress,posix-durability; echo "rc=$? secs=$(( $(date +%s)-s ))" ) > "$A/$name-run.log" 2>&1
    kill "$wp" 2>/dev/null; wait "$wp" 2>/dev/null
    ( cd "$W/out" && find . -type f -size -2M \( -name '*client*' -o -name 'd4-result.json' -o -name '*.md' \) -print0 \
        | while IFS= read -r -d '' f; do cp "$f" "$A/$name-$(echo "${f#./}" | tr / _)"; done )
    grep -rh "already holds" "$W/out" 2>/dev/null | head -3 > "$A/$name-holds.txt"
    ~/bin/edelete --force --delete "$W" > /dev/null
  done
done
echo done > "$A/alternate.done"
