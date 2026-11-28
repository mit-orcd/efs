#!/bin/bash
# The tests the four devel append commits added or changed, plain, TSan and
# ASan/UBSan, on Linux. usage, from the source root: append_linux.sh <log directory>
L=$1; mkdir -p "$L"; export TMPDIR=$HOME/efs-k171/tmp
step() { local n=$1; shift; local s=$(date +%s); timeout 120 "$@" >"$L/$n.log" 2>&1; local rc=$?; echo "$n rc=$rc seconds=$(( $(date +%s) - s ))" | tee -a "$L/summary.txt"; }
tests="append_cohort append_extent append_prepared append_reserve_budget append_stage_order client_memory pub_units"
for t in $tests; do step $t python3 tests/test_$t.py; done
step append_prepared-mutations python3 tests/test_append_prepared.py --mutations --sanitize
for san in thread address,undefined; do
    mkdir -p "$L/cc-$san"
    printf '#!/bin/sh\nexec /usr/bin/gcc -g -fsanitize=%s -fno-sanitize-recover=all "$@"\n' $san >"$L/cc-$san/cc"
    chmod +x "$L/cc-$san/cc"
    for t in $tests; do step $t-${san%%,*} env CC="$L/cc-$san/cc" PATH="$L/cc-$san:$PATH" TSAN_OPTIONS="halt_on_error=1 detect_deadlocks=0 exitcode=66" python3 tests/test_$t.py; done
done
step stage_busy_probe python3 scripts/evidence/k171/stage_busy_probe.py
echo "tsan warnings: $(cat "$L"/*-thread.log | grep -c 'WARNING: ThreadSanitizer')" >>"$L/summary.txt"
