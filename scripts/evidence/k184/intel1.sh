#!/bin/bash
# K184 runs on a private host. usage: intel1.sh ROOT SERIES   (ROOT holds src/{devel,hooks,fix}; output in ROOT/out)
# SERIES: unit | before | after-eio | det | long | mutants | stress TREE RUNS | load TREE RUNS | review (the short
# check after review, every step at most 280 s) | merged (merged head plus the mkdir runs; also needs src/devel) |
# mkroot (the mkdir runs in the mount root, on the trees `merged` built). Daemon ports 18700-18799 (run.py); unit tests run in
# a private network namespace. One run at a time; each is capped by timeout.
set -u
root=$1 series=$2; shift 2
out=$root/out/$series${1:+-$1}; mkdir -p "$out" "$root/tmp"
export TMPDIR=$root/tmp
run=$root/src/fix/scripts/evidence/k184/run.py
race_case() {  # TREE CASE, from the tree's root
    cd "$root/src/$1" || exit 2
    timeout 250 python3 "$run" "$root/src/fix/scripts/evidence/k184/mkdir_race.py" "$2" > "$out/$1-$2.log" 2>&1
    echo "mkdir $1 $2 rc=$? $(grep -E '^K184-MKDIR|Error|Traceback' "$out/$1-$2.log" | cut -c1-400 | tr '\n' ' ')" | tee -a "$out/summary.txt"
    for d in "$TMPDIR"/efs-k184-mkdir-*; do  # keep the daemon and mount logs, drop the stores
        [ -d "$d" ] && (cd "$d" && find . -name '*.log' -type f | tar -czf "$out/$1-$2-logs.tar.gz" -T -) && rm -rf "$d"
    done
}
case $series in
mkroot)
    for to in mkdev mk mkcheck; do
        race_case $to plain
        [ $to = mkcheck ] || race_case $to load-root
    done ;;
unit)
    cd "$root/src/fix" || exit 2
    make -j8 libefs.a efsd efs-fuse efs-mgmt tests/test_meta_apply > "$out/build.log" 2>&1 || { echo BUILD FAIL; exit 1; }
    timeout 900 unshare -rn sh -c 'ip link set lo up; ./tests/test_meta_apply' > "$out/test_meta_apply.log" 2>&1
    echo "test_meta_apply rc=$?" | tee "$out/summary.txt"
    timeout 1800 unshare -rn sh -c "ip link set lo up; bash $root/sliced.sh $root/src/fix tests/faults/test_create_retry_fault.py tests/faults/test_create_retry_integrated.py" > "$out/sliced.log" 2>&1
    echo "sliced rc=$?" | tee -a "$out/summary.txt"; cat "$out/sliced.log" >> "$out/summary.txt" ;;
before)
    # unfixed: one cluster per case, because a create abandoned there stays pending and blocks the mount's later ones
    cd "$root/src/hooks" || exit 2
    for case in moved conflict same; do
        timeout 300 python3 "$run" tests/test_k184_create_stale.py $case > "$out/hooks-$case.log" 2>&1
        echo "hooks $case rc=$? $(grep -E '^AssertionError' "$out/hooks-$case.log" | cut -c1-200)" | tee -a "$out/summary.txt"
    done
    rm -rf "$TMPDIR"/efs-k184-????????   # failed runs keep their work directory
    ;;
after-eio)  # unfixed: what the directory holds two seconds after the application got the error (observation, not a test)
    rm -rf "$root/src/obs"; cp -a "$root/src/hooks" "$root/src/obs"; cd "$root/src/obs" || exit 2
    python3 - <<'PY' || exit 1
from pathlib import Path
p = Path('tests/test_k184_create_stale.py'); s = p.read_text()
old = "    listing = sorted(os.listdir(b.path / case))\n"
new = ("    __import__('time').sleep(2)\n" + old +
       "    print('OBSERVED', case, result, target, 'listed' if target in listing else 'absent', flush=True)\n")
assert s.count(old) == 1; p.write_text(s.replace(old, new))
PY
    for case in moved conflict; do
        timeout 300 python3 "$run" tests/test_k184_create_stale.py $case > "$out/$case.log" 2>&1
        echo "$case $(grep '^OBSERVED' "$out/$case.log")" | tee -a "$out/summary.txt"
    done
    cd "$root" && rm -rf "$root/src/obs" "$TMPDIR"/efs-k184-???????? ;;
det)
    cd "$root/src/fix" || exit 2
    for i in $(seq 1 10); do
        start=$(date +%s.%N)
        timeout 300 python3 "$run" tests/test_k184_create_stale.py > "$out/fix-$i.log" 2>&1
        rc=$?
        echo "fix run $i rc=$rc s=$(echo "$(date +%s.%N) - $start" | bc) $(grep -E '^K184 ' "$out/fix-$i.log" | tr '\n' ' ')" | tee -a "$out/summary.txt"
    done
    ;;
long)     # daemon tests next to the changed paths; NOTRUN is reported, not passed
    cd "$root/src/fix" || exit 2
    make -j8 tests/faults/symlink-replay-client > "$out/build.log" 2>&1 || { echo BUILD FAIL; exit 1; }
    for t in test_k136_removed_parent.py test_k138_split_admission.py "test_k154_foreign_retry.py cross unlink" \
             "test_k154_foreign_retry.py cross rmdir" "test_k154_foreign_retry.py cross unlink txn" \
             "test_k154_prepared_retry.py unlink" "test_k154_prepared_retry.py rmdir" test_k48_readdir.py test_w130_dir_fault.py; do
        set -- $t
        log=$out/${t// /-}.log
        timeout 600 python3 "$run" tests/"$@" > "$log" 2>&1
        echo "long $t rc=$? $(grep -m1 NOTRUN "$log")" | tee -a "$out/summary.txt"
    done
    set -- ;;
mutants)
    # each mutant runs only the case it targets: a create it breaks would block the mount for the later cases
    for pair in ${MUTANTS:-no-stale-retry:conflict no-renew:moved no-eexist-refusal:same no-live-check:same no-layout-check:split}; do
        m=${pair%:*} case=${pair#*:}
        rm -rf "$root/src/mut"; cp -a "$root/src/fix" "$root/src/mut"; cd "$root/src/mut" || exit 2
        python3 - "$m" <<'PY' || exit 1
import sys
from pathlib import Path
path, old, new = {
 'no-stale-retry': ('src/client/efs_fuse/namespace.c', ' && rc!=EFS_ERR_STALE))break;', '))break;'),
 'no-renew': ('src/client/efs_fuse/namespace.c', 'if(renewed || ', 'if(1 || renewed || '),
 'no-eexist-refusal': ('src/server/raft_host.c', 'if(rc==EFS_OK && (births || by_txn)) {', 'if(rc==EFS_OK && births) {'),
 'no-live-check': ('src/server/raft_host.c', 'if (rc == EFS_OK && old.type != EFS_META_DENT_TOMBSTONE)', 'if (rc == EFS_OK && old.type == 255)'),
 'no-layout-check': ('src/meta/meta_apply/create.c', 'if (efs_kv_dentry_shard(parent, name, parent_row.layout) != shard)', 'if (0)'),
}[sys.argv[1]]
p = Path(path); s = p.read_text(); assert s.count(old) == 1, old; p.write_text(s.replace(old, new))
PY
        make -j8 efsd efs-fuse efs-mgmt tests/faults/efsd > "$out/$m-build.log" 2>&1 || { echo "$m BUILD FAIL" | tee -a "$out/summary.txt"; continue; }
        timeout 280 python3 "$run" tests/test_k184_create_stale.py $case > "$out/$m.log" 2>&1
        echo "mutant $m case $case rc=$? $(grep -E '^(K184 |AssertionError)' "$out/$m.log" | cut -c1-200 | tr '\n' ' ')" | tee -a "$out/summary.txt"
    done
    rm -rf "$root/src/mut" ;;
stress)   # the K175 stress shape: 8 writers + 8 statters, 60 s
    tree=$1 runs=$2
    cd "$root/src/$tree" || exit 2
    for i in $(seq 1 "$runs"); do
        d=$out/$i; mkdir -p "$d" "$root/tmp/s$i"
        TMPDIR=$root/tmp/s$i K175_SYS=$d/sys.txt EFS_OPID_TRACE=1 EFS_TXN_TRACE_STALE=1 \
            timeout -k 20 240 python3 "$run" scripts/evidence/k175/stress.py > "$d/test.txt" 2>&1
        rc=$?
        ev=$(echo "$root/tmp/s$i"/efs-k175-live-*/evidence)
        creates=$(awk '$2=="open-create"' "$d/sys.txt" | wc -l)
        errs=$(awk '$2=="open-create" && $4!="ok" {print $4}' "$d/sys.txt" | sort | uniq -c | tr '\n' ' ')
        stale=$(grep -o 'seq=[0-9]* .*rc=-14 probe=0' "$ev"/mnt*.log 2>/dev/null | sed 's/ parent=.*//' | sort -u | wc -l)
        sealed=$(cat "$ev"/n?.log 2>/dev/null | grep -c 'create-retained route moved')
        lat=$(awk '$2=="open-create" {print $3}' "$d/sys.txt" | sort -n | awk '{a[NR]=$1} END {if (NR) printf "p50=%d p99=%d max=%d", a[int((NR+1)/2)]/1000, a[int(NR*0.99)]/1000, a[NR]/1000}')
        failed=$(cat "$ev"/mnt*.log 2>/dev/null | grep -cE ' create .* failed \(')
        echo "$tree run $i rc=$rc creates=$creates create_errors=[$errs] failed_lines=$failed identities_answered_stale=$stale sealed=$sealed create_ms[$lat]" | tee -a "$out/summary.txt"
        (cat "$ev"/mnt*.log | grep -E ' create .* failed \(|rc=-14' ) > "$d/client-stale.txt" 2>/dev/null
        [ "$rc" = 0 ] && [ -z "$errs" ] && [ "$stale" = 0 ] || tar -czf "$d/logs.tar.gz" -C "$ev" . 2>/dev/null
        rm -rf "$root/tmp/s$i"
    done ;;
load)     # split_stress.py: directories that spread under load
    tree=$1 runs=$2
    cd "$root/src/$tree" || exit 2
    for mode in unique contended; do
        for i in $(seq 1 "$runs"); do
            d=$out/$mode-$i; mkdir -p "$d" "$root/tmp/l$mode$i"
            TMPDIR=$root/tmp/l$mode$i timeout -k 20 "${LOAD_TIMEOUT:-600}" python3 "$run" "$root/src/fix/scripts/evidence/k184/split_stress.py" $mode > "$d/test.txt" 2>&1
            rc=$?
            echo "$tree $mode run $i rc=$rc $(grep '^K184-RESULT' "$d/test.txt" | sed 's/ fixture .*//')" | tee -a "$out/summary.txt"
            ev=$(echo "$root/tmp/l$mode$i"/efs-k184-load-*/cluster)
            (cat "$ev"/mnt*.log | grep -E ' create .* failed \(' ) > "$d/client-failed.txt" 2>/dev/null
            [ "$rc" = 0 ] || tar -czf "$d/logs.tar.gz" -C "$ev" --exclude='n?' . 2>/dev/null
            rm -rf "$root/tmp/l$mode$i"
        done
    done ;;
review)
    cd "$root/src/fix" || exit 2
    timeout 280 make -j8 libefs.a efsd efs-fuse efs-mgmt tests/test_meta_apply tests/faults/efsd > "$out/build.log" 2>&1 || { echo BUILD FAIL | tee "$out/summary.txt"; exit 1; }
    timeout 280 unshare -rn sh -c 'ip link set lo up; ./tests/test_meta_apply' > "$out/test_meta_apply.log" 2>&1
    echo "test_meta_apply rc=$? $(tail -1 "$out/test_meta_apply.log")" | tee "$out/summary.txt"
    for t in create_admission_wait create_credentials fuse_open_reply k136_create_capture k161_retained_create_parent \
             retained_create_authority host_cover_route symlink_create_gate txn_stack_frames k150_reader_guard; do
        timeout 200 python3 tests/test_$t.py > "$out/$t.log" 2>&1
        echo "sliced $t rc=$? $(grep -m1 NOTRUN "$out/$t.log")" | tee -a "$out/summary.txt"
    done
    for i in 1 2 3; do
        timeout 120 python3 "$run" tests/test_k184_create_stale.py > "$out/fix-$i.log" 2>&1
        echo "fix run $i rc=$? $(grep -E '^(K184 |AssertionError)' "$out/fix-$i.log" | cut -c1-200 | tr '\n' ' ')" | tee -a "$out/summary.txt"
    done
    # unfixed code (the hooks tree) with this test: what the same mount answers after the EIO
    cp tests/test_k184_create_stale.py "$root/src/hooks/tests/"
    cd "$root/src/hooks" || exit 2
    timeout 280 make -j8 efs-fuse efs-mgmt tests/faults/efsd > "$out/hooks-build.log" 2>&1 || echo "hooks BUILD FAIL" | tee -a "$out/summary.txt"
    timeout 200 python3 "$run" tests/test_k184_create_stale.py moved > "$out/hooks-moved.log" 2>&1
    echo "unfixed moved rc=$? $(grep -E '^(K184 |AssertionError)' "$out/hooks-moved.log" | cut -c1-250 | tr '\n' ' ')" | tee -a "$out/summary.txt"
    rm -rf "$TMPDIR"/efs-k184-????????
    MUTANTS=no-layout-check:split "$0" "$root" mutants
    LOAD_TIMEOUT=200 "$0" "$root" load fix 1
    cat "$root/out/mutants/summary.txt" "$root/out/load-fix/summary.txt" >> "$out/summary.txt"
    rm -rf "$TMPDIR"/efs-k184-???????? ;;
merged)
    cd "$root/src/fix" || exit 2
    targets='efsd efs-fuse efs-mgmt tests/faults/efsd'
    timeout 280 make -j8 libefs.a $targets tests/test_meta_apply > "$out/build.log" 2>&1 || { echo BUILD FAIL | tee "$out/summary.txt"; exit 1; }
    timeout 280 unshare -rn sh -c 'ip link set lo up; ./tests/test_meta_apply' > "$out/test_meta_apply.log" 2>&1
    echo "test_meta_apply rc=$? $(tail -1 "$out/test_meta_apply.log")" | tee "$out/summary.txt"
    for i in 1 2 3; do
        timeout 120 python3 "$run" tests/test_k184_create_stale.py > "$out/fix-$i.log" 2>&1
        echo "held cases run $i rc=$? $(grep -E '^(K184 |AssertionError)' "$out/fix-$i.log" | cut -c1-200 | tr '\n' ' ')" | tee -a "$out/summary.txt"
    done
    race=$root/src/fix/scripts/evidence/k184/mkdir_race.py
    targets="libefs.a $targets"
    # devel and the merged head as they are, plus the two hold points; then the head with the apply check as well
    for tree in devel:mkdev fix:mk fix:mkcheck; do
        from=${tree%:*} to=${tree#*:}
        rm -rf "$root/src/$to"; cp -a "$root/src/$from" "$root/src/$to"; cd "$root/src/$to" || exit 2
        extra=; [ "$to" = mkcheck ] && extra=layout-check
        python3 "$race" patch . $extra > "$out/$to-patch.log" 2>&1 || { echo "$to PATCH FAIL" | tee -a "$out/summary.txt"; continue; }
        timeout 280 make -j8 $targets > "$out/$to-build.log" 2>&1 || { echo "$to BUILD FAIL" | tee -a "$out/summary.txt"; continue; }
        race_case "$to" spread
        [ "$to" = mkcheck ] || race_case "$to" load
    done
    sha256sum "$root"/src/{fix,mkdev,mk,mkcheck}/{tests/faults/efsd,efs-fuse} | sed "s|$root/src/||" > "$out/binaries.txt" ;;
*) echo unknown series; exit 2 ;;
esac
echo "series $series $* done" >> "$out/summary.txt"
