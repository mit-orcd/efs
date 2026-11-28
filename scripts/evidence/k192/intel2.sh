#!/bin/bash
# K192 runs on a private host. usage: intel2.sh ROOT TREE SERIES   (ROOT holds src/TREE, a git archive of the commit
# under test; output in ROOT/out/TREE-SERIES). SERIES: build | test | refusal | unit | long. Daemon ports 18800-18899;
# every run is capped by timeout. One series at a time.
set -u
root=$1 tree=$2 series=$3
out=$root/out/$tree-$series; mkdir -p "$out" "$root/tmp"
export TMPDIR=$root/tmp EFS_PORT_BASE=18800
cd "$root/src/$tree" || exit 2
run=$PWD/scripts/evidence/k184/run.py
say() { echo "$*" | tee -a "$out/summary.txt"; }
keep_logs() {  # NAME: stop what a run left, keep the daemon and mount logs of its work directories, drop the stores
    local d i=0 pid mnt
    for pid in $(ps -u "$USER" -o pid=,args= | awk -v t="$TMPDIR/" '$2 ~ /\/(efsd|efs-fuse)$/ && index($0, t) {print $1}'); do
        say "stopping leftover pid $pid"; kill -9 "$pid"
    done
    for mnt in $(awk -v t="$TMPDIR/" 'index($2, t) == 1 {print $2}' /proc/mounts); do fusermount3 -u -z "$mnt"; done
    for d in "$TMPDIR"/efs-k[0-9]*; do
        [ -d "$d" ] || continue
        i=$((i+1)); (cd "$d" && find . -name '*.log' -type f | tar -czf "$out/$1-$i-logs.tar.gz" -T -); rm -rf "$d"
    done
}
daemon() {  # NAME TEST [ARGS...]
    local name=$1; shift
    timeout 280 python3 "$run" "$@" > "$out/$name.log" 2>&1
    local rc=$?
    say "$tree $name rc=$rc"
    grep -E '^(K1[0-9][0-9][A-Z]?[ :-]|  K1|AssertionError|NOTRUN)|NOTRUN:' "$out/$name.log" | cut -c1-300 | tee -a "$out/summary.txt"
    keep_logs "$name"
}
case $series in
build)
    timeout 290 make -j8 libefs.a efsd efs-fuse efs-mgmt tests/faults/efsd > "$out/build.log" 2>&1; say "$tree build rc=$?"
    sha256sum efsd efs-fuse tests/faults/efsd | tee "$out/binaries.txt" ;;
test)
    for i in 1 2 3; do daemon "k192-$i" tests/test_k192_mknod_burst.py; done ;;
refusal)
    daemon refusal scripts/evidence/k192/refusal.py ;;
unit)  # the C unit tests that slice or link the changed client files, in a private network namespace
    timeout 290 unshare -rn sh -c 'ip link set lo up; for t in tests/test_pending_create_cleanup.py tests/test_create_credentials.py tests/test_fuse_lease_retention.py tests/test_open_retry_fairness.py tests/test_k21_retry_fairness.py; do python3 $t; echo "$t rc=$?"; done; make -j8 tests/test_open_interface && ./tests/test_open_interface; echo "test_open_interface rc=$?"' > "$out/unit.log" 2>&1
    say "unit rc=$?"; grep -E 'rc=|PASS|FAIL|rror' "$out/unit.log" | cut -c1-200 | tee -a "$out/summary.txt" ;;
long)
    timeout 150 make -j8 tests/faults/flock-client > "$out/build.log" 2>&1 || { say BUILD FAIL; exit 1; }
    for t in test_k184_create_stale.py test_k189_mkdir_exclusive.py test_k146_flock_release_retry.py; do
        daemon "${t%.py}" tests/"$t"
    done ;;
esac
say "series $series done"
