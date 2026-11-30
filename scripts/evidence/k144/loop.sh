#!/bin/sh
# loop.sh OUT RUN E3_WORKERS SECONDS: K144 series. From the root of a built tree (make all test-bins tests/faults/efsd).
# E3_WORKERS loops of scripts/evidence/k144/e3_capture.py 4, beside one loop each of the tests that ran during the
# failing gate window (gate-budget, fcstor007 gate 3). Every loop has its own user, network, mount and pid namespace
# (as that gate had), so no host port is used, and its own TMPDIR under RUN. OUT gets one log per run and runs.tsv.
# The first wrong read stops every loop (OUT/stop) and its work directory is packed to OUT/hit-*.tar.gz.
# SECONDS: no new run starts after it. NEIGHBOURS= (env) replaces the neighbour list, empty for none.
set -u
mkdir -p "$1" "$2" || exit 2
OUT=$(cd "$1" && pwd) RUN=$(cd "$2" && pwd) E3=$3
END=$(($(date +%s) + $4))
NEIGHBOURS=${NEIGHBOURS-"test_k185_read_truncate test_stop_blocked_stderr test_pump_logging test_d4_progress test_k33_bookkeeping test_w159_apply_wait"}
clean() { # a run directory: edelete where the host has it
    [ -d "$1" ] || return 0
    if [ -x "$HOME/bin/edelete" ]; then "$HOME/bin/edelete" --force --delete "$1" > /dev/null 2>&1; else rm -rf "$1"; fi
}

e3_loop() {
    w=$1 n=0
    while [ ! -e "$OUT/stop" ] && [ "$(date +%s)" -lt "$END" ]; do
        n=$((n + 1)) T=$RUN/e3-$w
        clean "$T"; mkdir -p "$T"
        s=$(date +%s)
        TMPDIR=$T timeout -k 10 900 python3 -u scripts/evidence/k144/e3_capture.py 4 > "$OUT/e3-$w-$n.log" 2>&1 < /dev/null
        rc=$?
        rounds=$(grep -c '^E3 catch-up round' "$OUT/e3-$w-$n.log")
        hit=0
        grep -qE 'K144 HIT|served wrong reads|mismatch len=' "$OUT/e3-$w-$n.log" && hit=1
        printf 'e3\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$w" "$n" "$rc" "$(($(date +%s) - s))" "$rounds" "$hit" "$s" >> "$OUT/runs.tsv"
        if [ $hit = 1 ]; then
            touch "$OUT/stop"
            tar czf "$OUT/hit-$w-$n.tar.gz" -C "$T" . && echo "packed hit-$w-$n.tar.gz" >> "$OUT/e3-$w-$n.log"
        fi
    done
}

neighbour_loop() {
    t=$1 n=0
    while [ ! -e "$OUT/stop" ] && [ "$(date +%s)" -lt "$END" ]; do
        n=$((n + 1)) T=$RUN/n-$t
        clean "$T"; mkdir -p "$T"
        s=$(date +%s)
        TMPDIR=$T timeout -k 10 600 python3 -u tests/$t.py > "$OUT/n-$t.log" 2>&1 < /dev/null
        rc=$?
        printf 'n\t%s\t%s\t%s\t%s\t-\t-\t%s\n' "$t" "$n" "$rc" "$(($(date +%s) - s))" "$s" >> "$OUT/runs.tsv"
        [ $rc = 0 ] || cp "$OUT/n-$t.log" "$OUT/n-$t-fail-$n.log"
    done
}

if [ "${K144_LOOP:-}" ]; then
    ip link set lo up || exit 2
    case $K144_LOOP in
        e3:*) e3_loop "${K144_LOOP#e3:}" ;;
        *) neighbour_loop "$K144_LOOP" ;;
    esac
    exit 0
fi
: > "$OUT/runs.tsv"
rm -f "$OUT/stop" "$OUT/done"
one() { K144_LOOP=$1 unshare -rnmpf --mount-proc --kill-child sh "$0" "$OUT" "$RUN" "$E3" "$((END - $(date +%s)))"; }
i=1
while [ $i -le "$E3" ]; do one "e3:$i" & i=$((i + 1)); done
for t in $NEIGHBOURS; do one "$t" & done
wait
echo done > "$OUT/done"
