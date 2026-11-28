#!/bin/bash
# Times one test beside three other two-slot daemon tests and a compile loop (not an 8-job gate).
# usage: load8.sh ROOT "TEST [ARGS...]" RUNS
# ROOT/src/head: the built tree under test; ROOT/src/load: a copy of it that the compile loop rebuilds. Output in
# ROOT/out/load. The test uses ports from 18800, the companions search from 18830, 18850 and 18870 upwards. The outer
# caller caps the whole run (timeout 280).
root=$1 test=$2 runs=$3
cd "$root/src/head" || exit 2
out=$root/out/load; mkdir -p "$out"; rm -f "$root/stop"
companion() {  # N PORT TEST ARGS...
    local n=$1 port=$2; shift 2
    mkdir -p "$root/tmp/c$n"
    while [ ! -e "$root/stop" ]; do
        TMPDIR=$root/tmp/c$n EFS_PORT_BASE=$port timeout 200 python3 scripts/evidence/k184/run.py "$@" > "$out/c$n.log" 2>&1
        echo "companion $n rc=$?" >> "$out/companions-$(basename ${test%% *} .py).log"
    done
}
companion 1 18830 tests/test_k189_name_matrix.py root nested --families-ab &
companion 2 18850 tests/test_k184_create_stale.py &
companion 3 18870 tests/test_k189_mkdir_exclusive.py &
(cd $root/src/load && while [ ! -e $root/stop ]; do timeout 200 make -B -j4 efsd tests/test_meta_apply > $out/compile.log 2>&1; echo compile rc=$? >> $out/companions-$(basename ${test%% *} .py).log; done) &
for r in $(seq 1 "$runs"); do
    from=$(date +%s.%N)
    TMPDIR=$root/tmp EFS_PORT_BASE=18800 timeout 250 python3 scripts/evidence/k184/run.py $test > "$out/$(basename ${test%% *} .py)-$r.log" 2>&1
    rc=$?
    echo "$(basename ${test%% *} .py) run $r rc=$rc $(python3 -c "import time;print(round(time.time()-$from,1))")s load $(cut -d' ' -f1 /proc/loadavg)" | tee -a "$out/summary.txt"
    grep -E "^K189[EC] cells|FAIL" "$out/$(basename ${test%% *} .py)-$r.log" | cut -c1-300 | tee -a "$out/summary.txt"
done
touch "$root/stop"; wait
sort "$out/companions-$(basename ${test%% *} .py).log" | uniq -c | tee -a "$out/summary.txt"
ps -u "$USER" -o pid=,args= | awk -v t="$root/" '$2 ~ /\/(efsd|efs-fuse)$/ && index($0, t) {print "leftover", $1}'
