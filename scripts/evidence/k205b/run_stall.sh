#!/bin/sh
# sh run_stall.sh <out dir> <rounds> <transport>:<built tree> ...
# One K205 stopped-member run (stall_long.py member 40; K205B_MODE names another of its modes, such as slowput) per
# cell per round, one cluster at a time, the cells in order
# so that builds alternate. Keeps each run's output and member and mount logs under <out dir>/<transport>-<tree tag>-<round>/
# and removes the run's stores. The tree tag is the name of the tree's parent directory. Ends with ALL-DONE.
# K205B_PORTS (first-last) bounds the listeners; EFS_K205B_RM names the tree delete command (ORCD:
# "$HOME/bin/edelete --force --delete"). Linux, FUSE; tests/faults/efsd of each tree built with trace_forward.py.
out=$1 rounds=$2
shift 2
here=$(cd "$(dirname "$0")" && pwd)
ports=${K205B_PORTS:?}
mkdir -p "$out/tmp"
for cell in "$@"; do
  tree=${cell#*:}
  for f in efs-fuse tests/faults/efsd; do
    echo "BUILD $(basename "$(dirname "$tree")") $f $(sha256sum "$tree/$f" | cut -c1-12)"
  done
done
n=1
while [ "$n" -le "$rounds" ]; do
  for cell in "$@"; do
    transport=${cell%%:*} tree=${cell#*:}
    tag=$transport-$(basename "$(dirname "$tree")")-$n
    mkdir -p "$out/$tag"
    (cd "$tree" && EFS_TRANSPORT=$transport TMPDIR="$out/tmp" K201_PORTS=$ports timeout -k 30 600 \
      python3 -u "$here/stall_long.py" "$tree" "${K205B_MODE:-member}" 40 < /dev/null > "$out/$tag/run.log" 2>&1)
    echo "RUN $tag rc=$?"
    for w in "$out"/tmp/efs-k201s-*; do
      [ -d "$w" ] || continue
      if grep -q " $w/" /proc/mounts; then echo "MOUNT LEFT $w"; continue; fi
      cp "$w"/s/*.log "$out/$tag/" 2>/dev/null
      ${EFS_K205B_RM:-rm -rf} "$w" > /dev/null
    done
    python3 "$here/summarize.py" "$out/$tag"
  done
  n=$((n + 1))
done
echo "LISTENERS-END $(ss -ltnH | awk '{print $4}' | grep -cE ":(192[0-9][0-9])\$")"
echo ALL-DONE
