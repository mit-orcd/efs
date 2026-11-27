#!/bin/bash
# K106: the by-hand live cases on two built trees, one run per invocation of a test, results kept as they come.
# Usage: live_cases.sh BASE FIX OUT   (K106_PORTS, K106_RUN_TIMEOUT as run_live.sh; resumes like it)
#   late-{unfixed,fixed}-N  inflight reportlate: the member stops 3.5 s after it took the first REPORT.
#   latesyncS-{unfixed,fixed}-N  reportlatesync: the member stops S seconds (0, 3.5) after it took a synchronous REPORT.
#   live-load-N, live-hog-N halt fsync with K106_NOSTOP=1 (large files; hog: twice nproc busy processes beside it).
#   read-sites-KIND         test_k114_read_sites_live.py on the fix.
# BASE needs this tree's two test files as tests/k106_late_inflight.py (its own tests do not have reportlate).
set -u
BASE=$1 FIX=$2 OUT=$3
P=$FIX/scripts/evidence/k106/ports.py
WORK=$(dirname "$FIX")/tmp
mkdir -p "$OUT" "$WORK"
run() { # name command...
    local name=$1 w=$WORK/c-$1 rc s t
    shift
    if [ -e "$OUT/$name.result" ]; then cat "$OUT/$name.result"; return; fi
    rm -rf "$w"
    mkdir -p "$w" "$OUT/$name.logs"
    { date -u +%FT%TZ; pgrep -a efsd; grep efs /proc/mounts; uptime; } >"$OUT/$name.preflight" 2>&1
    s=$(date +%s)
    env TMPDIR="$w" K106_KEEP=1 timeout -s INT "${K106_RUN_TIMEOUT:-600}" "$@" >"$OUT/$name.out" 2>&1
    rc=$?
    for t in "$w"/efs-k106*; do cp "$t"/ops.jsonl "$t"/c/*.log "$OUT/$name.logs/" 2>/dev/null; done
    rm -rf "$w"
    echo "$name rc $rc $(($(date +%s) - s)) s | $(grep -h '^K106\|PASS\|NOTRUN\|no member stopped\|AssertionError' "$OUT/$name.out" | tr '\n' ' ' | cut -c1-400)" | tee "$OUT/$name.result"
    sync
}
for i in 1 2 3; do
    run "late-unfixed-$i" python3 "$P" "$BASE/tests/k106_late_inflight.py" reportlate
    run "late-fixed-$i" python3 "$P" "$FIX/tests/test_k106_inflight_live.py" reportlate
done
for i in 1 2; do
    for late in 0 3.5; do
        run "latesync$late-unfixed-$i" env K106_LATE=$late python3 "$P" "$BASE/tests/k106_late_inflight.py" reportlatesync
        run "latesync$late-fixed-$i" env K106_LATE=$late python3 "$P" "$FIX/tests/test_k106_inflight_live.py" reportlatesync
    done
done
load=(env K106_NOSTOP=1 K106_SIZE=134217728 K106_THREADS=8 K106_HOLD=15 K106_QUOTA=16G python3 "$P" "$FIX/tests/test_k106_halt_fsync_live.py")
run live-load-1 "${load[@]}"
run live-load-2 "${load[@]}"
hogs=()
for i in $(seq $((2 * $(nproc)))); do
    timeout 600 python3 -c 'while True: pass' &
    hogs+=($!)
done
run live-hog-1 "${load[@]}"
run live-hog-2 "${load[@]}"
kill "${hogs[@]}"
for k in getchunks query mkdir; do
    run "read-sites-$k" python3 "$P" "$FIX/tests/test_k114_read_sites_live.py" "$k"
done
echo CASES-DONE
