#!/bin/bash
# K189 runs on a private host. usage: intel2.sh ROOT SERIES   (ROOT holds src/{hooks,fix}: git archives of the
# hooks-and-tests commit and of the fix; output in ROOT/out/SERIES). SERIES: build | unit | held | sliced | long |
# mutants | load | open (the two cases that fail today). Daemon ports 18800-18899; unit tests run in a private network namespace; every run is capped by
# timeout. One series at a time.
set -u
root=$1 series=$2
out=$root/out/$series; mkdir -p "$out" "$root/tmp"
export TMPDIR=$root/tmp EFS_PORT_BASE=18800
run=$root/src/fix/scripts/evidence/k184/run.py
targets='libefs.a efsd efs-fuse efs-mgmt tests/faults/efsd tests/test_meta_apply'
say() { echo "$*" | tee -a "$out/summary.txt"; }
keep_logs() {  # NAME: stop what a run left, keep the daemon and mount logs of its work directories, drop the stores
    local d i=0 pid mnt
    for pid in $(ps -u "$USER" -o pid=,args= | awk -v t="$TMPDIR/" '$2 ~ /\/(efsd|efs-fuse)$/ && index($0, t) {print $1}'); do
        say "stopping leftover pid $pid"; kill -9 "$pid"
    done
    for mnt in $(awk -v t="$TMPDIR/" 'index($2, t) == 1 {print $2}' /proc/mounts); do fusermount3 -u -z "$mnt"; done
    for d in "$TMPDIR"/efs-k1[0-9][0-9]-*; do
        [ -d "$d" ] || continue
        i=$((i+1)); (cd "$d" && find . -name '*.log' -type f | tar -czf "$out/$1-$i-logs.tar.gz" -T -); rm -rf "$d"
    done
}
daemon() {  # TREE NAME TEST [ARGS...], from that tree's root
    local tree=$1 name=$2; shift 2
    cd "$root/src/$tree" || exit 2
    timeout 280 python3 "$run" "$@" > "$out/$tree-$name.log" 2>&1
    local rc=$?
    say "$tree $name rc=$rc $(grep -E '^(K1[0-9][0-9][ -]|AssertionError|NOTRUN)|NOTRUN:' "$out/$tree-$name.log" | cut -c1-300 | tr '\n' ' ')"
    keep_logs "$tree-$name"
}
case $series in
build)
    for t in hooks fix; do
        cd "$root/src/$t" || exit 2
        timeout 290 make -j8 $targets > "$out/$t.log" 2>&1; say "$t build rc=$?"
    done
    sha256sum "$root"/src/{hooks,fix}/{tests/faults/efsd,efs-fuse} | sed "s|$root/src/||" > "$out/binaries.txt" ;;
unit)
    cd "$root/src/fix" || exit 2
    timeout 290 unshare -rn sh -c 'ip link set lo up; ./tests/test_meta_apply' > "$out/fix.log" 2>&1
    say "fix test_meta_apply rc=$? $(tail -1 "$out/fix.log")"
    cd "$root/src/hooks" || exit 2
    timeout 100 ./tests/test_meta_apply test_k189_mkdir_moved_route > "$out/hooks.log" 2>&1
    say "hooks test_k189_mkdir_moved_route rc=$? $(grep -m3 -i fail "$out/hooks.log" | tr '\n' ' ')" ;;
held)
    for c in root file spread; do daemon hooks "k189-$c" tests/test_k189_mkdir_exclusive.py $c; done
    for i in 1 2 3; do daemon fix "k189-default-$i" tests/test_k189_mkdir_exclusive.py; done
    for i in 1 2 3; do daemon fix "k184-$i" tests/test_k184_create_stale.py; done ;;
sliced)
    cd "$root/src/fix" || exit 2
    timeout 290 unshare -rn sh -c "ip link set lo up; bash scripts/evidence/k184/sliced.sh $root/src/fix tests/test_k150_reader_guard.py tests/test_txn_stack_frames.py" > "$out/sliced.log" 2>&1
    say "sliced rc=$?"; cat "$out/sliced.log" >> "$out/summary.txt" ;;
long)
    cd "$root/src/fix" || exit 2
    timeout 290 make -j8 tests/faults/symlink-replay-client > "$out/build.log" 2>&1 || { say BUILD FAIL; exit 1; }
    for t in test_k136_removed_parent.py test_k138_split_admission.py "test_k154_foreign_retry.py cross rmdir" \
             "test_k154_prepared_retry.py rmdir" test_k161_fault_hooks.py test_dir_ops_busy.py test_k48_readdir.py \
             test_w130_dir_fault.py; do
        set -- $t
        name=${t// /-}
        daemon fix "${name%.py}" tests/"$@"
    done ;;
mutants)
    # each mutant of the fix is run against the case that must kill it
    for pair in no-live-check:root version-guard:file no-layout-check:spread; do
        m=${pair%:*} c=${pair#*:}
        rm -rf "$root/src/mut"; cp -a "$root/src/fix" "$root/src/mut"; cd "$root/src/mut" || exit 2
        M=$m python3 - <<'PY' || { say "$m PATCH FAIL"; continue; }
import os
from pathlib import Path
m = os.environ['M']
def edit(path, old, new):
    p = Path(path); s = p.read_text()
    assert s.count(old) == 1, old
    p.write_text(s.replace(old, new))
if m == 'no-live-check':
    edit('src/server/raft_host.c', 'old.type != EFS_META_DENT_TOMBSTONE)\n        rc = EFS_ERR_STALE;', 'old.type != EFS_META_DENT_TOMBSTONE)\n        rc = EFS_OK;')
elif m == 'version-guard':
    edit('src/server/raft_host.c',
         'rc = host_prep_dentry_value(h, dsh, &t, &parts, k_dent, kd, d_before,\n                                            d_before_bytes, v_dent, &prefs[np], &hint);',
         'rc = host_prep_async(h, dsh, EFS_TXN_EXCL, &t, &parts, k_dent, kd,\n                    ({uint64_t v = 0; (void)efs_txn_ver_get(h->kv, k_dent, kd, &v); v;}),\n                    EFS_TXN_PUT, v_dent, sizeof(v_dent), &prefs[np], &hint);')
else:
    edit('src/meta/meta_apply/create.c',
         '    if (efs_kv_dentry_shard(parent, name, parent_row.layout) != dsh)\n        return EFS_ERR_STALE;\n    rc = efs_meta_apply_lookup',
         '    rc = efs_meta_apply_lookup')
PY
        timeout 290 make -j8 $targets > "$out/$m-build.log" 2>&1 || { say "$m BUILD FAIL"; continue; }
        daemon mut "$m" tests/test_k189_mkdir_exclusive.py "$c"
        if [ "$m" = no-layout-check ]; then
            timeout 100 ./tests/test_meta_apply test_k189_mkdir_moved_route > "$out/$m-unit.log" 2>&1
            say "$m unit rc=$?"
        fi
    done
    rm -rf "$root/src/mut" ;;
open)
    for c in late intent; do
        for t in hooks fix; do daemon $t "k189-$c" tests/test_k189_mkdir_exclusive.py $c; done
    done ;;
load)
    race=$root/src/fix/scripts/evidence/k184/mkdir_race.py
    for pair in create:unique create:contended mkdir:unique mkdir:contended; do
        op=${pair%:*} mode=${pair#*:}
        K184_OP=$op daemon fix "split-$op-$mode" "$root/src/fix/scripts/evidence/k184/split_stress.py" $mode
    done
    for c in load-root load; do daemon fix "mkdir-$c" "$race" $c; done ;;
*) echo unknown series; exit 2 ;;
esac
say "series $series done"
