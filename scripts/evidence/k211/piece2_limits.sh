#!/bin/bash
# piece2_limits.sh TREE  (K211 piece 2, after "piece2_tests.sh TREE units"): the shapes one, idle, closed and below-idle
# once, limit (a) (sync, two, four at pause 0 three times; sync and two at 0.2 s) and the K129 cells.
# Copy this script into a run directory that holds the built (or to be built) trees by name, without graphify-out/,
# and run it from there. Linux, ports 19500-19599, every step at most 290 s; leftover processes and mounts of this
# directory are stopped; exit 99 on a kernel error in the journal.
R=$(cd "$(dirname "$0")" && pwd); T=$1; P=$2; cd "$R/$T" || exit 2
export PYTHONDONTWRITEBYTECODE=1 EFS_EVIDENCE_PORTS=19500-19599 EFS_EVIDENCE_REUSE=1
mkdir -p "$R/logs/$T" "$R/tmp"
run() { # NAME COMMAND...
  local name=$1 start log rc; shift; start=$(date +%s); log=$R/logs/$T/$name.log; rm -rf "$R/tmp/$name"; mkdir -p "$R/tmp/$name"
  TMPDIR=$R/tmp/$name timeout -k 5 290 "$@" > "$log" 2>&1; rc=$?
  for p in /proc/[0-9]*; do x=$(readlink "$p/exe" 2>/dev/null) || continue
    case $x in "$R"/*) echo "SWEEP kill ${p#/proc/} $x"; kill -9 "${p#/proc/}" ;; esac; done
  awk -v b="$R" 'index($2,b)==1{print $2}' /proc/mounts | while read -r m; do echo "SWEEP umount $m"; fusermount3 -u -z "$m"; done
  echo "$name rc=$rc wall=$(( $(date +%s)-start ))s"
  [ $rc = 0 ] || tail -6 "$log" | cut -c1-300
  err=$(journalctl -k -p err --since "@$start" --no-pager 2>/dev/null | grep -v '^-- ')
  [ -z "$err" ] || { echo "KERNEL ERRORS, stopping:"; echo "$err" | tail -5; exit 99; }
  return $rc
}
shape() { # NAME-SUFFIX SHAPE
  run shape-$2-$1 python3 scripts/evidence/k190/append_beside.py 60 $2
  grep -aE '^append_beside: (shape|aborted)' "$R/logs/$T/shape-$2-$1.log" | cut -c1-900; }
for s in one idle closed below-idle; do K190_TRACE=$R/logs/$T/trace-$s-1 shape 1 $s; done
echo SHAPES DONE
for i in 1 2 3; do for m in sync two four; do
  run limit-$m-$i python3 scripts/evidence/k211/limit_a.py 60 $m 0
  grep -a '^RESULT' "$R/logs/$T/limit-$m-$i.log" | cut -c1-900
done; done
for m in sync two; do run limit-$m-p02 python3 scripts/evidence/k211/limit_a.py 60 $m 0.2
  grep -a '^RESULT' "$R/logs/$T/limit-$m-p02.log" | cut -c1-900; done
echo LIMIT DONE
for c in just append; do run k129-$c python3 scripts/evidence/facts/dead_appender.py --runs 3 --cells $c
  tail -8 "$R/logs/$T/k129-$c.log" | cut -c1-300; done
echo K129 DONE
