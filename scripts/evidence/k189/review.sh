#!/bin/bash
# K189 review runs on a private host. usage: review.sh ROOT SERIES [FIRST LAST]
# ROOT holds src/{base,head}: git archives of devel and of the branch; output in ROOT/out/SERIES. Daemon ports
# 18800-18899; every run is capped by timeout; one series at a time.
#   build   both trees (release efsd, efs-fuse; head also the fault build and test_meta_apply)
#   unit    head: test_meta_apply and the sliced and frame tests, in a private network namespace
#   held    head: the wired matrix cells (3 runs, timed), then the held K189 cases and K184
#   rate    create_rate.py, base and head alternated, pairs FIRST to LAST (default 1 to 3, about 70 s a pair)
set -u
root=$1 series=$2
out=$root/out/$series; mkdir -p "$out" "$root/tmp"
export TMPDIR=$root/tmp EFS_PORT_BASE=18800
say() { echo "$*" | tee -a "$out/summary.txt"; }
keep_logs() {  # NAME: stop what a run left, keep the daemon and mount logs of its work directories, drop the stores
    local d i=0 pid mnt
    for pid in $(ps -u "$USER" -o pid=,args= | awk -v t="$TMPDIR/" '$2 ~ /\/(efsd|efs-fuse)$/ && index($0, t) {print $1}'); do
        say "stopping leftover pid $pid"; kill -9 "$pid"
    done
    for mnt in $(awk -v t="$TMPDIR/" 'index($2, t) == 1 {print $2}' /proc/mounts); do fusermount3 -u -z "$mnt"; done
    for d in "$TMPDIR"/efs-k1[0-9]*; do
        [ -d "$d" ] || continue
        i=$((i+1)); (cd "$d" && find . -name '*.log' -type f | tar -czf "$out/$1-$i-logs.tar.gz" -T -); rm -rf "$d"
    done
}
daemon() {  # TREE NAME TEST [ARGS...], from that tree's root
    local tree=$1 name=$2; shift 2
    cd "$root/src/$tree" || exit 2
    local from=$(date +%s.%N)
    timeout 280 python3 "$root/src/head/scripts/evidence/k184/run.py" "$@" > "$out/$tree-$name.log" 2>&1
    local rc=$?
    say "$tree $name rc=$rc $(awk -v a="$from" -v b="$(date +%s.%N)" 'BEGIN{printf "%.1fs", b-a}')"
    grep -E '^(K189T |K189M cells|K189M unexpected|K1[89][0-9] .*(PASS|FAIL)|AssertionError|NOTRUN)' "$out/$tree-$name.log" | cut -c1-300 | tee -a "$out/summary.txt"
    keep_logs "$tree-$name"
}
case $series in
build)
    cd "$root/src/base" && timeout 140 make -j8 libefs.a efsd efs-fuse efs-mgmt > "$out/base.log" 2>&1; say "base build rc=$?"
    cd "$root/src/head" && timeout 140 make -j8 libefs.a efsd efs-fuse efs-mgmt tests/faults/efsd tests/test_meta_apply > "$out/head.log" 2>&1; say "head build rc=$?"
    mkdir -p "$root/src/base/tests/faults"
    sha256sum "$root"/src/{base,head}/{efsd,efs-fuse} "$root/src/head/tests/faults/efsd" | sed "s|$root/src/||" | tee "$out/binaries.txt" ;;
unit)
    cd "$root/src/head" || exit 2
    timeout 290 unshare -rn sh -c "ip link set lo up; ./tests/test_meta_apply > $out/meta.log 2>&1; echo test_meta_apply rc=\$?; bash scripts/evidence/k184/sliced.sh $root/src/head tests/test_k136_create_capture.py tests/test_txn_stack_frames.py tests/test_k150_reader_guard.py" > "$out/unit.log" 2>&1
    say "unit rc=$?"; tail -1 "$out/meta.log" | tee -a "$out/summary.txt"; cut -c1-200 "$out/unit.log" | tee -a "$out/summary.txt" ;;
held)
    for i in 1 2 3; do daemon head "ab-$i" tests/test_k189_name_matrix.py root nested --families-ab; done
    daemon head k189-held tests/test_k189_mkdir_exclusive.py
    daemon head k184 tests/test_k184_create_stale.py ;;
rate)
    for i in $(seq "${3:-1}" "${4:-3}"); do
        if [ $((i % 2)) = 1 ]; then order="base head"; else order="head base"; fi
        for t in $order; do daemon "$t" "rate-$i" "$root/src/head/scripts/evidence/k189/create_rate.py"; done
    done ;;
esac
say "series $series done"
