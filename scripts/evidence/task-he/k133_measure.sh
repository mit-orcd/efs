#!/bin/bash
# K133 measurement sequence (Task HE). Usage: k133_measure.sh DEVEL_TREE FIX_TREE OUTDIR [SECS]
# Both trees built (`make -j8; make tests/faults/efsd`). Runs k133_run.py (900 s by default), strictly one at a time,
# alternating devel and fix; each run's output goes to OUTDIR/<n>-<tree>-<remount|steady>.log; OUTDIR/SHA256SUMS at the end.
# Order: three alternating remount pairs (devel first, fix first, devel first), then fix and devel without remounts,
# then fix without remounts again. Remount every 60 s. TMPDIR must be set (under $HOME, never /data1).
set -u
DEV=$1 FIX=$2 OUT=$3 SECS=${4:-900}
mkdir -p "$OUT"
run() { # n tree dir rotate label
  local n=$1 tree=$2 dir=$3 rot=$4 label=$5
  echo "$n $tree $label start $(date -u +%FT%TZ) load: $(cut -d' ' -f1-3 /proc/loadavg)" >>"$OUT/status"
  ( cd "$dir" && python3 scripts/evidence/task-he/k133_run.py "$SECS" "$rot" >"$OUT/$n-$tree-$label.log" 2>&1; echo "rc=$?" >>"$OUT/$n-$tree-$label.log" )
  echo "$n $tree $label end   $(date -u +%FT%TZ) load: $(cut -d' ' -f1-3 /proc/loadavg)" >>"$OUT/status"
}
run 1 devel "$DEV" 60 remount;  run 2 fix "$FIX" 60 remount
run 3 fix   "$FIX" 60 remount;  run 4 devel "$DEV" 60 remount
run 5 devel "$DEV" 60 remount;  run 6 fix "$FIX" 60 remount
run 7 fix   "$FIX" 0 steady;    run 8 devel "$DEV" 0 steady
run 9 fix   "$FIX" 0 steady
(cd "$OUT" && sha256sum *.log >SHA256SUMS)
echo measure-done >>"$OUT/status"
