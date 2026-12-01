#!/bin/sh
# checks.sh RUNDIR [TREE]: make test, the stack-frame check, the append sanitizer entries and the three mutant scripts of
# the built tree RUNDIR/TREE (default fix). Result lines and DONE in RUNDIR/out/checks.txt.
R=$1; t=${2:-fix}; O=$R/out/checks.txt; . $R/env
cd $R/$t || exit 1
mkdir -p scripts/evidence/k189 scripts/evidence/k205 scripts/evidence/k219
ns() { unshare -rnm sh -c 'ip link set lo up && mount -t tmpfs none /dev/infiniband && exec "$@"' sh "$@"; }
s=$(date +%s); ns timeout -k 30 1500 make -k -j16 test > $R/out/make-test.log 2>&1; echo "make-test rc=$? $(($(date +%s)-s))s" >> $O
python3 tests/test_txn_stack_frames.py > $R/out/stack.log 2>&1; echo "stack-frames rc=$? $(tail -1 $R/out/stack.log)" >> $O
for m in tsan asan; do
  EFS_SAN_ONLY=append_cohort unshare -rn timeout -k 30 900 bash tests/sanitizer_check.sh $m > $R/out/san-$m.log 2>&1
  echo "append_cohort $m rc=$? $(tail -1 $R/out/san-$m.log)" >> $O
done
for m in k219/unit_mutants.py "k205/mutants_utimens.py ." "k189/report_mutants.py ."; do
  n=${m%%/*}
  timeout -k 30 1500 python3 scripts/evidence/$m > $R/out/mutants-$n.log 2>&1
  echo "mutants $m rc=$? $(tail -1 $R/out/mutants-$n.log | cut -c1-200)" >> $O
done
echo DONE >> $O
