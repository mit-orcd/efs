#!/bin/bash
# piece2_shrink.sh PAIRS WITHOUT WITH  (K211 piece 2 beside another mount's shrinks, K208), both trees built by
# "piece2_tests.sh TREE units". Member 1 leads both groups (K204_LEADERS places them otherwise), shrink every 0.3 s, 16 writer files, 120 s of load, one run
# of each tree side by side, port ranges swapped every pair. Counts fixed before the first run: unit refusals,
# "(finisher abort)" lines, rc=-35 receipts, report-no-progress lines, fsync() EIO, p99 and longest.
# Copy this script into a run directory that holds the built (or to be built) trees by name, without graphify-out/,
# and run it from there. Linux, ports 19500-19599, every step at most 290 s; leftover processes and mounts of this
# directory are stopped; exit 99 on a kernel error in the journal.
R=$(cd "$(dirname "$0")" && pwd); A=$2; B=$3; test -x "$R/$A/efsd" && test -x "$R/$B/efsd" || exit 2; export PYTHONDONTWRITEBYTECODE=1 EFS_EVIDENCE_REUSE=1
mkdir -p "$R/logs/shrink2"
one() { # TREE PAIR PORTS
  local d=$R/tmp/shrink-$1-$2 o=$R/logs/shrink2/$1-$2 k f rc
  rm -rf "$d"; mkdir -p "$d" "$o"; cd "$R/$1" || exit 1
  TMPDIR=$d K204_LEADERS=${K204_LEADERS:-1,1} K208_GAP_S=0.3 K209_KEEP=1 EFS_EVIDENCE_PORTS=$3 timeout -k 20 280 \
    python3 -u scripts/evidence/k185/gate_ports.py "$PWD/scripts/evidence/k209/stress.py" 120 16 > "$o/run.log" 2>&1; rc=$?
  for k in "$d"/efs-k208s-*/k208s; do for f in "$k"/*.log; do [ -f "$f" ] && cp "$f" "$o/"; done; done
  echo "$1 pair $2 rc=$rc ports=$3: $(grep -a '^ran ' "$o/run.log" | cut -c1-200)"
  grep -aE '^(leaders|fsync\(\) ms|  [0-9]+ x )' "$o/run.log" | cut -c1-200
  echo "  $1-$2 no-progress=$(grep -ac report-no-progress "$o/a.log") sync-fail=$(grep -ac report-sync-fail "$o/a.log") unit-busy=$(cat "$o"/n[0-9].log | grep -ac 'report-receipt .* how=ran rc=-13 .* phase=unit ') aborted-receipts=$(cat "$o"/n[0-9].log | grep -ac 'report-receipt id=.* rc=-35 ') finisher-abort=$(cat "$o"/n[0-9].log | grep -ac '(finisher abort)')"
}
sweep() { for p in /proc/[0-9]*; do x=$(readlink "$p/exe" 2>/dev/null) || continue
    case $x in "$R"/*) echo "SWEEP kill ${p#/proc/} $x"; kill -9 "${p#/proc/}" ;; esac; done
  awk -v b="$R" 'index($2,b)==1{print $2}' /proc/mounts | while read -r m; do echo "SWEEP umount $m"; fusermount3 -u -z "$m"; done; }
drop() { if [ -x "$HOME/bin/edelete" ]; then "$HOME/bin/edelete" --force --delete "$1" > /dev/null; else rm -rf "$1"; fi; }
for i in $(seq 1 "${1:-6}"); do
  if [ $((i % 2)) = 1 ]; then P=19500-19549; Q=19550-19599; else P=19550-19599; Q=19500-19549; fi
  start=$(date +%s)
  one $A "$i" $P > "$R/logs/shrink2/$A-$i.sum" 2>&1 & one $B "$i" $Q > "$R/logs/shrink2/$B-$i.sum" 2>&1 & wait
  cat "$R/logs/shrink2/$A-$i.sum" "$R/logs/shrink2/$B-$i.sum"; sweep
  drop "$R/tmp/shrink-$A-$i"; drop "$R/tmp/shrink-$B-$i"
  err=$(journalctl -k -p err --since "@$start" --no-pager 2>/dev/null | grep -v '^-- ')
  [ -z "$err" ] || { echo "KERNEL ERRORS, stopping:"; echo "$err" | tail -5; exit 99; }
done
echo SHRINK DONE
