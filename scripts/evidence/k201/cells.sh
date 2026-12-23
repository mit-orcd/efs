#!/bin/bash
# cells.sh TREE: one mounted run per forced cell (MODES x CIS). TREE is a throwaway copy of the commit with
# trace_patch.py, then cells_patch.py, applied. STORE is the run's own directory on the data volume.
set -u
cd "$1" && : "${STORE:?}" "${OUT:?}" && mkdir -p "$OUT"
make -j24 all tests/faults/efsd tests/faults/fullwait-client > "$OUT/build.log" 2>&1 || { echo "build failed"; exit 1; }
for mode in ${MODES:-gone pin-before pin-after omit}; do for k in ${CIS:-1 2 3 4 5 6}; do
  n=$mode-$k; d=$STORE/$n; mkdir -p "$d/tmp"
  K201_CELL="$mode $k" TMPDIR=$d/tmp EFS_STORE_ROOT=$d timeout -k 15 300 python3 tests/test_k201_mounted.py dropped \
      > "$OUT/cell-$n.log" 2>&1; rc=$?
  echo "$n rc=$rc $(grep -E '^K201-CELL|Error' "$OUT/cell-$n.log" | tail -1)"   # a failing run keeps $d
done; done
