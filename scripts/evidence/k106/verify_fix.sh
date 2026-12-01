#!/bin/bash
# K106: checks of a fix tree against a base tree on one Linux host, no other test of ours on the private ports.
# Usage: verify_fix.sh BASE FIX OUT   (BASE a built tree of the base commit, FIX an unbuilt or built tree of the fix)
# K106_PORTS (ports.py, default 18800-18899), K106_RUN_TIMEOUT seconds per check (default 600). A finished check is
# not run again, so the same command resumes after a host reboot.
# A FIX tree from before the one-hello mark has dial_counted and no dial_first: run the script as of that tree.
# before-*: the fix's new test files against the base's product source (expected to fail).
# after-*: the same scenarios on the fix (three solo runs where a tests/budgets.tsv row needs a time).
set -u
BASE=$1 FIX=$2 OUT=$3
mkdir -p "$OUT"
WORK=$(dirname "$FIX")/tmp
mkdir -p "$WORK"
(cd "$FIX" && make -j8 tests/faults/efsd efs-fuse efs-mgmt efsd) >"$OUT/build.log" 2>&1 || { echo build failed; exit 1; }
(cd "$FIX" && sha256sum efsd efs-fuse tests/faults/efsd) >"$OUT/build.sha256"

run() { # name dir command...
    local name=$1 dir=$2 w=$WORK/v-$1 s rc t
    shift 2
    if [ -e "$OUT/$name.result" ]; then cat "$OUT/$name.result"; return; fi
    rm -rf "$w"; mkdir -p "$w"
    s=$(date +%s%N)
    (cd "$dir" && env TMPDIR="$w" K106_KEEP=1 timeout -s INT "${K106_RUN_TIMEOUT:-600}" "$@") >"$OUT/$name.out" 2>&1
    rc=$?
    t=$(( ($(date +%s%N) - s) / 10000000 ))
    mkdir -p "$OUT/$name.logs"
    cp "$w"/*/c/*.log "$OUT/$name.logs/" 2>/dev/null || rmdir "$OUT/$name.logs"
    rm -rf "$w"
    echo "$name rc $rc $((t / 100)).$(printf %02d $((t % 100))) s | $(grep -h '^K106\|PASS\|NOTRUN' "$OUT/$name.out" | tail -3 | tr '\n' ' ' | cut -c1-260)" | tee "$OUT/$name.result"
    sync
}

before=$WORK/before
rm -rf "$before"; mkdir -p "$before"
cp -r "$BASE/src" "$BASE/include" "$before/"
cp -r "$FIX/tests" "$before/"
cp "$FIX/src/client/client_internal.h" "$before/src/client/" # the field the new tests name; no logic
for c in dial_cut dial_marked dial_first dial_answered dial_answered_silent gating; do run "before-$c" "$before" python3 tests/test_node_waiter_cut.py $c; done
run before-read-sites-report "$before" python3 tests/test_k114_read_sites.py report
run before-inflight-report "$BASE" env K106_EXPECT_VERDICTS=2 python3 "$FIX/scripts/evidence/k106/ports.py" "$BASE/tests/test_k106_inflight_live.py" report
rm -rf "$before"

L="python3 scripts/evidence/k106/ports.py tests/test_k106_inflight_live.py"
for i in 1 2 3; do
    for c in report reportrewrite; do run "after-inflight-$c-$i" "$FIX" env K106_EXPECT_VERDICTS=2 $L $c; done
    for c in dial_cut dial_marked dial_first dial_answered dial_answered_silent; do run "after-$c-$i" "$FIX" python3 tests/test_node_waiter_cut.py $c; done
done
run after-inflight-commit "$FIX" env K106_EXPECT_VERDICTS=2 $L commit
for c in truncate append create chmod utimens xattr flock; do
    run "after-false-cut-$c" "$FIX" python3 scripts/evidence/k106/ports.py tests/test_k114_false_cut.py $c
done
(cd "$FIX" && make tests/test_k122_late_report) >>"$OUT/build.log" 2>&1
run after-k122-unit "$FIX" ./tests/test_k122_late_report
for c in "" two delta two-delta control; do
    run "after-k122-late-${c:-one}" "$FIX" python3 scripts/evidence/k106/ports.py tests/test_k122_late_report.py $c
done
echo VERIFY-DONE
