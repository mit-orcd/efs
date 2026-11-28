#!/bin/sh
# K188: sh scripts/evidence/k188/disk_load.sh 1 2 3 4 5   (from a built tree; one run of the held-append test per
# argument beside 8 CPU busy loops and a repeated 256 MiB flush on the disk of TMPDIR; keep the whole call under 280 s).
# Log of run N: $TMPDIR/k188-load-N.log. Pin ports on a shared host before running.
: "${TMPDIR:?set TMPDIR to a directory on the disk to load}"
pids=
for i in 1 2 3 4 5 6 7 8; do timeout 280 sh -c 'while :; do :; done' >/dev/null 2>&1 & pids="$pids $!"; done
timeout 280 sh -c 'while :; do dd if=/dev/zero of="$TMPDIR/k188-load" bs=1M count=256 conv=fsync status=none; done' >/dev/null 2>&1 &
pids="$pids $!"
for r in "$@"; do
    s=$(date +%s.%N)
    # --foreground: only the test is signalled, so its own cleanup stops the members
    timeout --foreground -s INT 80 python3 tests/test_k188_held_append.py ${CASE:-} >"$TMPDIR/k188-load-$r.log" 2>&1
    rc=$?
    echo "load$r rc=$rc secs=$(echo "$(date +%s.%N) - $s" | bc)"
    grep -E '^(rewrite|cut)|PASS|SETUP|^AssertionError' "$TMPDIR/k188-load-$r.log" | cut -c1-220
done
kill $pids 2>/dev/null
wait
rm -f "$TMPDIR/k188-load"
