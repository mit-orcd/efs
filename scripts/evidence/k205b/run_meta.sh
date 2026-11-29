#!/bin/sh
# sh run_meta.sh <out dir> <rounds> <built tree> ...: what each call returns with one member frozen for 40 s. Over
# rdma, tests/test_k106_halt_fsync_live.py with its metadata calls (K106_META=1, K106_HOLD=40), the trees in turn each
# round, then per call name the number made, the errnos and the longest duration (per_op.py). The tree tag is the name
# of the tree's parent directory. K205B_PORTS and EFS_K205B_RM as in run_live.sh. Ends with ALL-DONE.
out=$1 rounds=$2
shift 2
here=$(cd "$(dirname "$0")" && pwd)
rm_tree=${EFS_K205B_RM:-rm -rf}
mkdir -p "$out/tmp"
n=1
while [ "$n" -le "$rounds" ]; do
  for tree in "$@"; do
    tag=meta-$(basename "$(dirname "$tree")")-$n
    TMPDIR="$out/tmp" K106_QUOTA=16G K106_META=1 K106_HOLD=40 EFS_K205B_RM=true timeout -k 30 500 \
      python3 -u "$here/live_over.py" "$tree" rdma test_k106_halt_fsync_live.py < /dev/null > "$out/$tag.log" 2>&1
    echo "META $tag rc=$?"
    grep -E '^K106 halt fsync|put-window failures|^live_over [a-z]' "$out/$tag.log" | cut -c1-200 | sed 's/^/    /'
    for w in "$out"/tmp/efs-k205b-live-*; do
      [ -d "$w" ] || continue
      if grep -q " $w/" /proc/mounts; then echo "MOUNT LEFT $w"; continue; fi
      for ops in "$w"/efs-k106-*/ops.jsonl; do
        python3 "$here/per_op.py" "$ops"
        cp "$ops" "$out/$tag.ops.jsonl"
      done
      cp "$w"/efs-k106-*/c/mnt.log "$out/$tag.mnt.log"
      $rm_tree "$w" > /dev/null
    done
  done
  n=$((n + 1))
done
echo ALL-DONE
