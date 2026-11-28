#!/bin/bash
# K189 family C runs on a private host. usage: familyc.sh ROOT SERIES [ARGS...]
# ROOT holds src/head (git archive of the commit under test: Makefile include src tests scripts deps); output in
# ROOT/out/SERIES. Daemon ports 18800-18899; every command is capped by timeout; one series at a time.
#   build               libefs, daemons (release and fault build) and the unit tests
#   unit                test_meta_apply, test_sim, test_txn, the sliced and frame tests, in a private network namespace
#   matrix NAME ARGS... one run of tests/test_k189_name_matrix.py ARGS
#   existing            tests/test_k189_split_existing.py (unlink and rename of an existing name against the split)
#   rates RUNS          familyc_rates.py in turns on src/before (a build without the check) and src/head
#   split-rate          the product-threshold forced split (split_rate.py)
set -u
root=$1 series=$2; shift 2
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
cd "$root/src/head" || exit 2
case $series in
build)
    timeout 290 make -j16 libefs.a efsd efs-fuse efs-mgmt tests/faults/efsd tests/test_meta_apply tests/test_sim \
        tests/test_txn > "$out/build.log" 2>&1
    say "build rc=$?"
    grep -m10 -E 'error:|warning:' "$out/build.log" | cut -c1-200
    sha256sum efsd efs-fuse tests/faults/efsd | tee "$out/binaries.txt" ;;
unit)
    for t in test_meta_apply test_sim test_txn; do
        timeout 200 unshare -rn sh -c "ip link set lo up; ./tests/$t" > "$out/$t.log" 2>&1
        say "$t rc=$? $(tail -1 "$out/$t.log" | cut -c1-200)"
    done
    timeout 280 unshare -rn sh -c "ip link set lo up; bash scripts/evidence/k184/sliced.sh $PWD tests/test_txn_stack_frames.py tests/test_apply_unsupported.py tests/mkdir_alloc_claim_gate.py tests/test_k126_rename_split_absent.py tests/test_k161_retained_create_parent.py tests/test_k189_still_local.py" > "$out/sliced.log" 2>&1
    say "sliced rc=$?"; cut -c1-200 "$out/sliced.log" | tail -20 | tee -a "$out/summary.txt" ;;
matrix)
    name=$1; shift
    from=$(date +%s)
    timeout 285 python3 scripts/evidence/k184/run.py tests/test_k189_name_matrix.py "$@" > "$out/$name.log" 2>&1
    rc=$?
    say "$name rc=$rc $(( $(date +%s) - from ))s"
    grep -E '^(K189M cells|K189M unexpected|AssertionError|NOTRUN)' "$out/$name.log" | cut -c1-300 | tee -a "$out/summary.txt"
    keep_logs "$name" ;;
rates)
    for i in $(seq 1 "$1"); do
        for tree in before head; do
            (cd "$root/src/$tree" && timeout 280 python3 scripts/evidence/k184/run.py \
                "$root/src/head/scripts/evidence/k189/familyc_rates.py") > "$out/$tree-$i.log" 2>&1
            say "$tree-$i rc=$?"
            grep -E '^(K189R [a-z]+:|AssertionError)' "$out/$tree-$i.log" | cut -c1-200 | tee -a "$out/summary.txt"
            keep_logs "$tree-$i"
        done
    done ;;
existing)
    timeout 200 python3 scripts/evidence/k184/run.py tests/test_k189_split_existing.py > "$out/existing.log" 2>&1
    say "existing rc=$?"
    grep -E '^(K189E|AssertionError|NOTRUN)' "$out/existing.log" | cut -c1-300 | tee -a "$out/summary.txt"
    keep_logs existing ;;
split-rate)
    timeout 285 python3 scripts/evidence/k184/run.py scripts/evidence/k189/split_rate.py > "$out/split.log" 2>&1
    say "split-rate rc=$?"
    grep -E '^(K189|AssertionError|NOTRUN)' "$out/split.log" | cut -c1-300 | tail -30 | tee -a "$out/summary.txt"
    keep_logs split ;;
esac
say "series $series done"
