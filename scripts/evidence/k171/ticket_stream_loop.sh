#!/bin/bash
# K171: the stream binary of tests/test_k171_ticket_wait.py under TSan, many
# times, alone or beside busy loops. Linux (gdb for a run that does not end),
# from the source root; under 300 s.
# usage: ticket_stream_loop.sh <log directory> <busy loops> <runs>
set -u
L=$(mkdir -p "$1" && cd "$1" && pwd); n=$2; runs=$3
# The test builds three binaries and runs them: this wrapper keeps them instead.
printf '#!/bin/sh\ncp "$1" "%s/"\n' "$L" >"$L/keep"; chmod +x "$L/keep"
EFS_TEST_TSAN=1 EFS_LEAK_WRAP="$L/keep" timeout 120 python3 tests/test_k171_ticket_wait.py >"$L/build.log" 2>&1 || exit 1
pids=()
trap 'for p in ${pids[@]+"${pids[@]}"}; do kill $p 2>/dev/null; done' EXIT
for i in $(seq 1 "$n"); do timeout 250 sh -c 'while :; do :; done' & pids+=($!); done
[ "$n" -eq 0 ] || sleep 5 # let the load average show the busy loops
echo "load $(cat /proc/loadavg)"; bad=0; start=$(date +%s)
for i in $(seq 1 "$runs"); do
    [ $(($(date +%s) - start)) -lt 180 ] || break
    s=$(date +%s%N)
    TSAN_OPTIONS="halt_on_error=0 die_after_fork=0 detect_deadlocks=0 exitcode=66" "$L/stream" >"$L/run-$i.out" 2>&1 & p=$!
    if ! timeout 60 tail -s 0.05 --pid=$p -f /dev/null; then
        echo "run $i STILL RUNNING after 60 s"; timeout 30 gdb -batch -p $p -ex 'thread apply all bt' >"$L/run-$i.stacks" 2>&1; kill -KILL $p
    fi
    wait $p; rc=$?; [ $rc -eq 0 ] || bad=$((bad + 1))
    echo "run $i rc=$rc ms=$((($(date +%s%N) - s) / 1000000))"
done
echo "busy=$n failed=$bad load $(cat /proc/loadavg)"
[ $bad -eq 0 ]
