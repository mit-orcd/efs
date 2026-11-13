#!/bin/bash
# K128 park round, measurement: the park tree against the base tree (the same tree without the park), PAIRS alternating pairs.
# usage: park_measure.sh <base-tree> <park-tree> <outdir> [pairs, default 5]
# Both trees are built (make -j8; make -j8 tests/faults/efsd) and trace-patched (park_trace_patch.py: base = REPORT line
# only) by the caller. Every run starts only when the host's 1-minute load is below 2 (the load is written next to the
# result); the base tree runs the park tree's test files and utimens_cost.py. Per run: utimens_cost.py parts a and b at 8
# and 64 lanes (200 utimensat calls beside the writer, the writer alone for the same wall time) and the `stall` gate
# (tests/test_k128_writer_stall.py, 8 lanes, an 8 s window). Needs TMPDIR on the host (never /data1, /data2).
set -u
BASE=$1; PARK=$2; OUT=$3; PAIRS=${4:-5}
mkdir -p "$OUT"
for f in tests/test_k128_writer_stall.py tests/test_k128_utimens_writer.py tests/k33_daemons.py scripts/evidence/k121/utimens_cost.py; do cp "$PARK/$f" "$BASE/$f"; done
quiet() { # wait until the 1-minute load is below 2 (at most 2 hours)
  n=0
  while :; do
    l=$(cut -d' ' -f1 /proc/loadavg)
    if awk -v l="$l" 'BEGIN{exit !(l<2)}'; then echo "$l"; return 0; fi
    n=$((n+1)); [ "$n" -gt 360 ] && { echo "$l"; return 1; }
    sleep 20
  done
}
run_arm() { # name tree dir
  name=$1; tree=$2; d=$OUT/$3; mkdir -p "$d"
  l=$(quiet) || { echo "$name: load stayed above 2 (last $l)" > "$d/NOTRUN"; return; }
  echo "$l" > "$d/load_start_utimens_cost"
  (cd "$tree" && python3 scripts/evidence/k121/utimens_cost.py --lanes 8,64 --b-lanes 8,64 --calls 200 --runs 1 --no-c --out "$d") > "$d/utimens_cost.log" 2>&1
  echo "$?" > "$d/utimens_cost.rc"
  l=$(quiet) || { echo "$name: load stayed above 2 before stall" > "$d/NOTRUN_stall"; return; }
  echo "$l" > "$d/load_start_stall"
  (cd "$tree" && python3 tests/test_k128_writer_stall.py) > "$d/stall.log" 2>&1
  echo "$?" > "$d/stall.rc"
}
i=1
while [ "$i" -le "$PAIRS" ]; do
  if [ $((i % 2)) -eq 1 ]; then
    run_arm base "$BASE" "base-$i"; run_arm park "$PARK" "park-$i"
  else
    run_arm park "$PARK" "park-$i"; run_arm base "$BASE" "base-$i"
  fi
  i=$((i+1))
done
echo MEASURE_DONE > "$OUT/DONE"
