#!/bin/sh
# checks.sh RUNDIR: the report-wait sanitizer entries and the hand-off mutants of the built tree RUNDIR/head, then
# ../k189/checks.sh on it (make test, stack frames, the append sanitizer entry, the mutant scripts). Result lines and
# DONE in RUNDIR/out/checks.txt.
R=$1; . $R/env
cd $R/head || exit 1
for m in tsan asan; do
  EFS_SAN_ONLY=k165_report_wait unshare -rn timeout -k 30 900 bash tests/sanitizer_check.sh $m > $R/out/san-k165-$m.log 2>&1
  echo "k165_report_wait $m rc=$? $(tail -1 $R/out/san-k165-$m.log)" >> $R/out/checks.txt
done
timeout -k 30 900 python3 scripts/evidence/k148/handoff_mutants.py . > $R/out/mutants-handoff.log 2>&1
echo "mutants handoff rc=$? $(tail -1 $R/out/mutants-handoff.log)" >> $R/out/checks.txt
exec sh scripts/evidence/k189/checks.sh $R head
