#!/bin/bash
# k216-runs.sh WORK TREE: K216 proof and load runs of tests/test_pump_logging.py.
#   WORK  empty directory for the logs and test runs
#   TREE  built checkout of the head under test (efs-fuse, efs-mgmt, tests/faults/efsd)
# Env: BASE_DIR (required: tests/test_pump_logging.py and scripts/evidence/pump-logging/pump_logging_profile.py
#      as of e0d74a62a, without the fix), MAKE_ARGS (one extra make argument, e.g. FUSE_LIBS=...),
#      EDELETE (tree delete tool, ~/bin/edelete; passing runs' directories are removed with it),
#      REPS (proof runs per arm, 3), RUNS (load runs, 100), PAR (load runs at once, 4).
# Proof: "late" is a member whose statistics line waits 20 s after it first has something to print
# (BASE's test fails as in the gate, the fixed test passes); "never" logs it only when forced (the
# fixed test must still fail). Load: RUNS runs of the unmodified TREE.
# Everything runs in one user+net+mount namespace: from sibling namespaces scripts/client.sh stop
# refuses, because it cannot read the other run's efs-fuse /proc/PID/cwd.
set -u
[ $# = 2 ] || { sed -n '2,8p' "$0"; exit 2; }
if [ -z "${K216_INSIDE:-}" ]; then
    export K216_INSIDE=1
    exec unshare -rnm sh -c 'ip link set lo up && exec bash "$0" "$@"' "$(realpath "$0")" "$@"
fi
export W=$(realpath "$1") T=$(realpath "$2")
export EDELETE=${EDELETE:-$HOME/bin/edelete}
REPS=${REPS:-3} RUNS=${RUNS:-100} PAR=${PAR:-4}
: "${BASE_DIR:?}"
mkdir -p "$W/log" "$W/tmp"

for m in late never; do
    cp -a "$T" "$W/$m" || exit 2
    python3 - "$W/$m/src/server/iostats.c" $m <<'Q' || exit 2
import sys
from pathlib import Path
p = Path(sys.argv[1]); s = p.read_text()
if sys.argv[2] == 'late':
    old = '    if (!any && !force)\n        return;\n'
    new = old + '    { static uint64_t first; if (!first) first = now; if (!force && now - first < 20000000ull) return; }\n'
else:
    old = '    if (!force && now - g_last_dump_us < 5000000ull)\n        return;\n'
    new = '    if (!force)\n        return;\n'
assert s.count(old) == 1, old
p.write_text(s.replace(old, new))
Q
    make -C "$W/$m" -j8 ${MAKE_ARGS:+"$MAKE_ARGS"} efs-fuse efs-mgmt tests/faults/efsd > "$W/log/build-$m.log" 2>&1 || { echo build failed: $m; exit 2; }
done
cp -a "$W/late" "$W/late-base" || exit 2
for f in tests/test_pump_logging.py scripts/evidence/pump-logging/pump_logging_profile.py; do
    cp "$BASE_DIR/$f" "$W/late-base/$f" || exit 2
done

run() { # tree name
    mkdir -p "$W/tmp/$2"
    local s=$(date +%s) rc
    (cd "$1" && TMPDIR="$W/tmp/$2" PYTHONUNBUFFERED=1 timeout 300 python3 -u tests/test_pump_logging.py) > "$W/log/$2.log" 2>&1
    rc=$?
    echo "$2 rc=$rc s=$(( $(date +%s) - s )) $(grep -h '^AssertionError' "$W/log/$2.log" | cut -c1-150)"
    [ $rc != 0 ] || "$EDELETE" --force --delete "$W/tmp/$2" > /dev/null
}
export -f run
for i in $(seq "$REPS"); do run "$W/late-base" late-base-$i; run "$W/late" late-fix-$i; run "$W/never" never-fix-$i; done
uptime
seq "$RUNS" | xargs -P "$PAR" -I{} bash -c 'run "$T" load-{}'
uptime; echo ALLDONE
