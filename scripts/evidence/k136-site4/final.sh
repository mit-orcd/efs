#!/bin/bash
# Run inside an owned screen, after all previous owned workloads have ended.
# Requires the T3 host lock. Raw outputs and gate failures are never removed.
set -u
A=$HOME/efs-artifacts/t3-20261114
T=$HOME/efs-t3/final
export TMPDIR=$HOME/efs-t3/tmp
export EFS_GIT_ID=${EFS_GIT_ID:?set exact archived source commit}
export EFS_GIT_BRANCH=codex/t3-k136-site4-20261114
if [ "${T3_RESUME:-}" != mutant ]; then
for phase in build gates live; do
    python3 "$T/scripts/evidence/k136-site4/run.py" "$phase" final > "$A/final-$phase-driver.log" 2>&1
    rc=$?; echo "$rc" > "$A/final-$phase-driver.rc"
    if [ "$rc" != 0 ]; then exit "$rc"; fi
done
fi
python3 "$T/scripts/evidence/k136-site4/mutant.py" > "$A/final-mutant-driver.log" 2>&1
rc=$?; echo "$rc" > "$A/final-mutant-driver.rc"
if [ "$rc" != 0 ]; then exit "$rc"; fi
cd "$T" || exit 2
for mode in asan tsan; do
    EFS_SAN_JOBS=8 EFS_SAN_LOGDIR="$HOME/efs-t3/san-$mode" bash tests/sanitizer_check.sh "$mode" > "$A/final-$mode.log" 2>&1
    rc=$?; echo "$rc" > "$A/final-$mode.rc"
    if [ "$rc" != 0 ]; then exit "$rc"; fi
done
python3 "$T/scripts/evidence/k136-site4/run.py" pairs base final > "$A/final-pairs-driver.log" 2>&1
rc=$?; echo "$rc" > "$A/final-pairs-driver.rc"
exit "$rc"
