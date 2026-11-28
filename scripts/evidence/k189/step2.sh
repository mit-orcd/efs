#!/bin/bash
# K189 step 2 on a private Linux host with FUSE and unprivileged user namespaces.
# usage: step2.sh ROOT SERIES...   ROOT/src/{base,fix,dev}: git archives of the tests-only commit, of the fix and of
# devel (dev: frames only). Output in ROOT/out. SERIES: build unit before held matrix load mutants frames eio rate mknod.
# Every daemon run is capped at 285 s; daemon ports 18800-18899; leftovers are stopped by exact pid.
set -u
root=$1; shift
out=$root/out; mkdir -p "$out" "$root/tmp"
export TMPDIR=$root/tmp EFS_PORT_BASE=18800
targets='libefs.a efsd efs-fuse efs-mgmt tests/faults/efsd tests/test_meta_apply'
matrix=tests/test_k189_name_matrix.py held=tests/test_k189_mkdir_exclusive.py
say() { echo "$*" | tee -a "$out/summary.txt"; }
clean() {  # NAME: stop what a run left; keep the logs of work directories a run kept, drop their stores
    local d i=0 pid mnt
    for pid in $(ps -u "$USER" -o pid=,args= | awk -v t="$TMPDIR/" '$2 ~ /\/(efsd|efs-fuse)$/ && index($0, t) {print $1}'); do
        say "stopping leftover pid $pid"; kill -9 "$pid"
    done
    for mnt in $(awk -v t="$TMPDIR/" 'index($2, t) == 1 {print $2}' /proc/mounts); do fusermount3 -u -z "$mnt"; done
    for d in "$TMPDIR"/efs-k1[0-9][0-9]*; do
        [ -d "$d" ] || continue
        i=$((i+1)); (cd "$d" && find . -name '*.log' -type f | tar -czf "$out/$1-$i-logs.tar.gz" -T -); rm -rf "$d"
    done
}
run() {  # TREE NAME SCRIPT [ARGS...]
    local tree=$1 name=$2; shift 2
    cd "$root/src/$tree" || exit 2
    local start rc; start=$(date +%s)
    timeout 285 python3 scripts/evidence/k184/run.py "$@" > "$out/$name.log" 2>&1
    rc=$?
    say "$name rc=$rc $(( $(date +%s) - start ))s $(grep -E '^(K189M cells|K1[0-9][0-9][ -]|AssertionError|NOTRUN)|NOTRUN:' "$out/$name.log" | cut -c1-200 | tr '\n' ' ')"
    clean "$name"
}
build() {  # TREE
    cd "$root/src/$1" || exit 2
    timeout 290 make -j8 $targets > "$out/build-$1.log" 2>&1; say "build $1 rc=$?"
}
for series in "$@"; do
case $series in
build)
    build base; build fix
    (cd "$root/src" && sha256sum {base,fix}/{tests/faults/efsd,efs-fuse}) > "$out/binaries.txt" ;;
unit)
    cd "$root/src/fix" || exit 2
    timeout 290 unshare -rn sh -c 'ip link set lo up; ./tests/test_meta_apply' > "$out/unit.log" 2>&1
    say "test_meta_apply rc=$? $(tail -1 "$out/unit.log")"
    timeout 100 unshare -rn sh -c 'ip link set lo up; python3 tests/test_mkdir_admission_apply.py' > "$out/admission.log" 2>&1
    say "test_mkdir_admission_apply rc=$? $(tail -1 "$out/admission.log" | cut -c1-200)" ;;
before)
    for c in intent link; do run base "base-held-$c" $held $c; done
    run base base-matrix-hashed $matrix hashed ;;
held)
    for i in 1 2 3; do run fix "held-$i" $held; done
    run fix held-late $held late
    for i in 1 2 3; do run fix "k184-$i" tests/test_k184_create_stale.py; done ;;
matrix)
    for s in root nested splitting split-during hashed; do run fix "matrix-$s" $matrix $s; done
    for i in 1 2 3; do run fix "matrix-root-during-$i" $matrix root-during --part $i/3; done ;;
load)
    # every shape-and-pair that failed held before the fix, and the hashed pairs whose delayed call is new there
    pairs=()
    for s in nested root split-during splitting; do
        for p in link:creat link:link link:mkdir link:mknod link:symlink rename:mkdir; do pairs+=("$s:$p"); done
    done
    for s in nested root split-during; do
        for p in rename:creat rename:link rename:mknod rename:symlink; do pairs+=("$s:$p"); done
    done
    pairs+=(splitting:rename:link split-during:rename:rename root:mkdir:creat root:mkdir:mknod root:symlink:mkdir
            hashed:link:creat hashed:link:mkdir hashed:rename:mkdir hashed:mkdir:creat)
    for ((i = 0; i < ${#pairs[@]}; i += 14)); do
        K189M_LOAD_S=9 run fix "load-$i" $matrix --load 300 "${pairs[@]:i:14}"
        K189M_JITTER=16 K189M_LOAD_S=9 run fix "jitter-$i" $matrix --load 400 "${pairs[@]:i:14}"
    done
    grep -h '^K189M load ' "$out"/load-*.log "$out"/jitter-*.log | cut -c1-300 >> "$out/summary.txt" ;;
mutants)  # each part removed from the fix; the named run must fail
    for m in link-guard file-busy mkdir-busy; do
        rm -rf "$root/src/mut"; cp -a "$root/src/fix" "$root/src/mut"; cd "$root/src/mut" || exit 2
        M=$m python3 - <<'PY' || { say "$m PATCH FAIL"; continue; }
import os
from pathlib import Path
m = os.environ['M']
def edit(path, old, new):
    p = Path(path); s = p.read_text()
    assert s.count(old) == 1, old
    p.write_text(s.replace(old, new))
r, c = 'src/server/raft_host.c', 'src/meta/meta_apply/create.c'
if m == 'link-guard':
    edit(r, 'host_fault_hold_file("EFS_FAULT_LINK_HOLD_TXN_FILE");\n#endif\n    if (rc == EFS_OK)\n        rc = host_dentry_capture_free(h, k_dent, kd, d_before, &d_before_bytes);\n',
         'host_fault_hold_file("EFS_FAULT_LINK_HOLD_TXN_FILE");\n#endif\n    uint64_t dver = 0;\n    (void)d_before_bytes;\n    if (rc == EFS_OK)\n        rc = efs_txn_ver_get(h->kv, k_dent, kd, &dver);\n')
    edit(r, 'rc = host_prep_dentry_value(h, dsh, &t, &parts, k_dent, kd,\n                                            d_before, d_before_bytes, v_dent,\n                                            NULL, &hint);',
         '(void)d_before;\n                rc = host_prep(h, dsh, EFS_TXN_EXCL, &t, &parts, k_dent, kd, dver,\n                               EFS_TXN_PUT, v_dent, sizeof(v_dent), &hint);')
else:
    shard = 'shard' if m == 'file-busy' else 'dsh'
    edit(c, f'    rc = create_name_busy(kv, parent, parent_row.layout, {shard}, name);\n    if (rc != EFS_OK)\n        return rc;\n', '')
PY
        timeout 290 make -j8 $targets > "$out/build-$m.log" 2>&1 || { say "$m BUILD FAIL"; continue; }
        case $m in
        link-guard) run mut "mutant-$m" $held link ;;
        file-busy)  run mut "mutant-$m" $held intent ;;
        mkdir-busy) run mut "mutant-$m" $matrix nested --first link --second mkdir ;;
        esac
    done
    rm -rf "$root/src/mut" ;;
frames)
    cd "$root/src/fix" || exit 2
    timeout 285 python3 scripts/evidence/k189/frames.py "$root/src/dev" "$root/src/fix" > "$out/frames.log" 2>&1
    say "frames rc=$?"
    timeout 100 python3 tests/test_txn_stack_frames.py > "$out/frames-test.log" 2>&1
    say "test_txn_stack_frames rc=$? $(tail -1 "$out/frames-test.log")" ;;
eio)  # where a delayed mkdir's EIO comes from: print a successful mkdir reply that is not a directory, keep the logs
    rm -rf "$root/src/mut"; cp -a "$root/src/fix" "$root/src/mut"; cd "$root/src/mut" || exit 2
    python3 - <<'PY' || { say "eio PATCH FAIL"; continue; }
from pathlib import Path
def edit(path, old, new):
    p = Path(path); s = p.read_text()
    assert s.count(old) == 1, old
    p.write_text(s.replace(old, new))
edit('src/server/raft_host.c', '        host_stat_from_row(&crow, &st);\n    if (dirop_fail_on(rc))\n        efs_telemetry_log(0, "raft-host: mkdir parent=',
     '        host_stat_from_row(&crow, &st);\n    if (rc == EFS_OK && !S_ISDIR(crow.mode))\n        fprintf(stderr, "k189-probe: mkdir name=%s answers ok mode=%o ino=%llu made=%llu\\n", name,\n                (unsigned)crow.mode, (unsigned long long)dent.ino, (unsigned long long)ino);\n    if (dirop_fail_on(rc))\n        efs_telemetry_log(0, "raft-host: mkdir parent=')
edit('tests/test_k189_name_matrix.py', 'cl.close(keep=False)', 'cl.close(keep=True)')
PY
    timeout 290 make -j8 $targets > "$out/build-eio.log" 2>&1 || { say "eio BUILD FAIL"; continue; }
    run mut eio $matrix root-during --first mkdir --second creat
    for f in "$out"/eio-*-logs.tar.gz; do tar -xzOf "$f"; done | grep -a 'k189-probe' > "$out/eio-probe.txt"
    say "eio probe lines $(wc -l < "$out/eio-probe.txt") $(head -3 "$out/eio-probe.txt" | cut -c1-200 | tr '\n' ' ')"
    rm -rf "$root/src/mut" ;;
rate) run fix split-rate scripts/evidence/k189/split_rate.py; grep '^K189R' "$out/split-rate.log" | cut -c1-250 >> "$out/summary.txt" ;;
mknod) run fix mknod-enomem scripts/evidence/k189/mknod_enomem.py; grep '^K189P mknod' "$out/mknod-enomem.log" >> "$out/summary.txt" ;;
*) say "unknown series $series"; exit 2 ;;
esac
say "series $series done"
done
