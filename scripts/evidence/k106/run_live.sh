#!/bin/bash
# K106: run tests/test_k106_halt_fsync_live.py N times on one Linux host, keep every run's text logs.
# Usage: run_live.sh SRC OUT N [KEY=VAL ...]   (SRC a built tree, OUT an artifact directory)
# Each run: preflight (foreign efsd, the private ports, efs mounts), K106_QUOTA=16G, private ports, stores deleted.
# Environment: K106_PORTS (default 18800-18899), K106_RUN_TIMEOUT seconds per run (default 600). A run with a result
# file is not run again, so the same command resumes a series after a host reboot.
set -u
SRC=$1 OUT=$2 N=$3
shift 3
WORK=$(dirname "$SRC")/tmp
mkdir -p "$OUT" "$WORK"
export K106_PORTS=${K106_PORTS:-18800-18899}
busy() { ss -Hltn | awk -v lo="${K106_PORTS%-*}" -v hi="${K106_PORTS#*-}" '{p = $4; sub(/.*:/, "", p)} p+0 >= lo+0 && p+0 <= hi+0'; }
pass=0
for i in $(seq -w 1 "$N"); do
    if [ -e "$OUT.stop" ]; then echo "stopped by $OUT.stop before run $i"; N=$((10#$i - 1)); break; fi
    d=$OUT/run$i
    w=$WORK/$(basename "$OUT")-run$i
    if [ -e "$d/result" ]; then
        grep -q ' rc 0 ' "$d/result" && pass=$((pass + 1))
        continue
    fi
    rm -rf "$w"
    mkdir -p "$d" "$w"
    {
        date -u +%FT%TZ; echo 'efsd:'; pgrep -a efsd; echo 'ports:'; busy
        echo 'efs mounts:'; grep efs /proc/mounts; uptime
    } >"$d/preflight.txt" 2>&1
    if [ -n "$(busy)" ]; then echo "run $i: ports $K106_PORTS busy, stop"; exit 3; fi
    s=$(date +%s)
    env TMPDIR="$w" K106_QUOTA=16G K106_KEEP=1 "$@" timeout -s INT "${K106_RUN_TIMEOUT:-600}" \
        python3 "$SRC/scripts/evidence/k106/ports.py" "$SRC/tests/test_k106_halt_fsync_live.py" >"$d/test.out" 2>&1
    rc=$?
    for t in "$w"/efs-k106-*; do cp "$t"/ops.jsonl "$t"/c/*.log "$d/"; done
    rm -rf "$w"
    [ $rc -eq 0 ] && pass=$((pass + 1))
    echo "run $i rc $rc $(($(date +%s) - s)) s | $(grep -m1 'K106 halt fsync:' "$d/test.out" | sed 's/, work .*//') |$(grep -m1 'client log:' "$d/test.out") | $(grep -m1 AssertionError "$d/test.out" | cut -c1-200)" | tee "$d/result"
    sync
    if grep -q NOTRUN "$d/test.out"; then echo NOTRUN; exit 3; fi
done
echo "TOTAL pass $pass of $N"
