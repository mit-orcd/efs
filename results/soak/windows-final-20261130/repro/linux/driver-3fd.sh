#!/bin/bash
set -uo pipefail
unset EFS_TEST_SANITIZE EFS_TEST_TSAN EFS_SANITIZE EFS_RPC_PROF EFS_PUT_PHASE_DIAGNOSTICS EFS_FAULTS ASAN_OPTIONS UBSAN_OPTIONS TSAN_OPTIONS
export CC=gcc
ROOT=/tmp/efs-winperm-w176-3fdce1ddb9d4-fcstor008-a1
EV=/home/erbmi1/efs-artifacts/windows-permission-final-20261130/3fdce1ddb9d4-fcstor008-a1
REF=3fdce1ddb9d44f0496484e509d740a6465beddcd
[ "$(cat "$ROOT/OWNER_SOURCE")" = "$REF" ] || exit 42
[ "$(cat "$ROOT/PRIOR_0DA_CLOSURE_REVIEWED")" = '0da6848f1d0fb502c4378e2c1dc4b3bb69734395 terminal independently-closed zero-owned-resources' ] || exit 44
[ "$(id -u)" != 0 ] || exit 44
[ "$(gcc -dumpversion | cut -d. -f1)" = 11 ] || exit 44
[ ! -e "$ROOT/source" ] && [ ! -e "$ROOT/deps" ] && [ ! -e "$EV/driver.start.utc" ] || exit 43
finish() { rc=$?; printf '%s\n' "$rc" > "$EV/driver.exit"; date -u +%FT%TZ > "$EV/driver.end.utc"; exit "$rc"; }
trap finish EXIT
date -u +%FT%TZ > "$EV/driver.start.utc"
printf '%s  %s\n' e3a999b451c634c40c010634bbf86867a438c8bbcce4210a1ab34dee37e43b3d "$ROOT/source.tar.gz" | sha256sum -c - || exit 45
printf '%s  %s\n' 2f45e5a0e1e73a09040b18d5a4d941e25fbdc6e15dd7aa1ea780cb4521121e06 "$ROOT/source-files.json" a58dbf808b38cb9fc8b34ebf6454947983dfca9154e2cd74c642c6208422fbd7 "$ROOT/cc-proof.py" | sha256sum -c - || exit 45
chmod 700 "$ROOT/cc-proof.py" || exit 45
mkdir "$ROOT/source" "$ROOT/deps" "$ROOT/tmp" || exit 46
tar -xzf "$ROOT/source.tar.gz" -C "$ROOT/source" || exit 46
python3 - "$ROOT/source" "$ROOT/source-files.json" "$REF" <<'VERIFY_SOURCE'
import hashlib,json,pathlib,sys
root=pathlib.Path(sys.argv[1]); manifest=json.loads(pathlib.Path(sys.argv[2]).read_text())
assert manifest['source_commit']==sys.argv[3]
actual={p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob('*') if p.is_file()}
expected={r['path']:r['sha256'] for r in manifest['files']}
assert actual==expected, ('source file manifest mismatch', sorted(set(actual)^set(expected)))
print('exact source file manifest PASS',len(actual))
VERIFY_SOURCE
[ "$?" = 0 ] || exit 46
cp -a /home/erbmi1/efs-artifacts/t1t4-d66-transfer-20261128/libfuse-3.16.2 "$ROOT/deps/libfuse" || exit 47
cp -a /home/erbmi1/efs-artifacts/t1t4-gate-prereqs-20261128/valgrind-headers "$ROOT/deps/valgrind-headers" || exit 48
printf '%s  %s\n' fb55609c67087ec72de3338a7bf99e2c3ef87fba85cb65b70a1d3eac59bd6f7e "$ROOT/deps/libfuse/lib/libfuse3.so.3.16.2" 06e4839a3f45e1bc0f7767f6c48f0d9222d0fa0b0753911d5a8b6ec24886bf5a "$ROOT/deps/valgrind-headers/usr/include/valgrind/memcheck.h" | sha256sum -c - || exit 49
sed -i "s|^prefix=.*|prefix=$ROOT/deps/libfuse|" "$ROOT/deps/libfuse/lib/pkgconfig/fuse3.pc"
mkdir -p "$ROOT/deps/cluster/lib" || exit 52
for file in cluster.sh ct-up.sh gw-up.sh lib/client-stop.sh lib/client-user.sh lib/transfer.sh; do
    cp "/home/erbmi1/efs-artifacts/t1t4-gate-prereqs-20261128/cluster/$file" "$ROOT/deps/cluster/$file" || exit 52
done
cp /home/erbmi1/efs-artifacts/t1t4-gate-prereqs-20261128/cluster-301e-identity.json "$EV/cluster-export-identity.json" || exit 52
find "$ROOT/deps/cluster" -type f -exec sha256sum {} \; > "$EV/cluster-export-sha256.txt"
printf '%s  %s\n' 890effa1b38ab50bc69a1b6e3b1ca8d15557f27549ba70183f556ed6183205c6 "$EV/cluster-export-identity.json" | sha256sum -c - || exit 52
python3 - "$ROOT/deps/cluster" "$EV/cluster-export-identity.json" <<'CLUSTER_CHECK'
import hashlib, json, pathlib, sys
root = pathlib.Path(sys.argv[1])
identity = json.loads(pathlib.Path(sys.argv[2]).read_text())
expected = {
    'cluster.sh': 'd92bb84728f0cba9f61858fd010f9eb39ae7d355ccd313040380f89285cabb4a',
    'ct-up.sh': '5a11a31903d20e9031549225e3a7f4d73cdf39ec62952c0f50fe94ce2fc5368e',
    'gw-up.sh': '6fbe5a6d91e652a3c5139b24db507c815be24300acf1cd4efc942baed37c8edb',
    'lib/client-stop.sh': '2677f68ad70e2a1587b9587a3c26626a7c94f19253611a8c32050328f05d98b4',
    'lib/client-user.sh': '0986c89d923d330e902d6d23284a37879871cc07c4046318243b1f8161933f06',
    'lib/transfer.sh': 'bd36074788bdf1ac82eda33f27cdce60c32cbf7c0fe3ffda1397bc5e21015e18',
}
if identity.get('source_commit') != '301e21671afec9025e8a1f08735e49bf6cac2a0c' or identity.get('files') != expected:
    raise SystemExit('cluster export identity mismatch')
actual = {name: hashlib.sha256((root/name).read_bytes()).hexdigest() for name in expected}
if actual != expected:
    raise SystemExit('cluster export file hash mismatch')
print('cluster export identity and six file hashes PASS')
CLUSTER_CHECK
[ "$?" = 0 ] || exit 52
export EFS_CLUSTER_SCRIPTS="$ROOT/deps/cluster"
export EFS_FUSE_PREFIX="$ROOT/deps/libfuse" CPATH="$ROOT/deps/valgrind-headers/usr/include" TMPDIR="$ROOT/tmp"
export PKG_CONFIG_PATH="$EFS_FUSE_PREFIX/lib/pkgconfig"
[ "$(pkg-config --modversion fuse3)" = 3.16.2 ] || exit 50
pkg-config --cflags --libs fuse3 > "$EV/fuse-flags.txt"
export EFS_GIT_ID=$REF EFS_GIT_BRANCH=agent/windows-final-w176-20261130 EFS_GIT_DESCRIBE=${REF:0:12}
export EFS_BUILD_TIME=$(date -u +%FT%TZ) EFS_BUILD_JOBS=8 EFS_TEST_JOBS=8
printf '%s\n' "$REF" > "$EV/source.commit"
printf '%s\n' "$EFS_BUILD_TIME" > "$EV/build.utc"
gcc --version > "$EV/compiler.txt"
cd "$ROOT/source" || exit 51
failures=0
run_gate() {
    name=$1; bound=$2; shift 2
    date -u +%FT%TZ > "$EV/$name.start.utc"
    printf '%q ' "$@" > "$EV/$name.command"; printf '\n' >> "$EV/$name.command"
    timeout -k30 "$bound" "$@" > "$EV/$name.log" 2>&1
    result=$?
    printf '%s\n' "$result" > "$EV/$name.exit"
    date -u +%FT%TZ > "$EV/$name.end.utc"
    [ "$result" = 0 ] || failures=$((failures+1))
}
owned_idle() {
    python3 - "$ROOT" "$EV/$1.ownership.json" <<'OWNED'
import json,os,pathlib,sys
root=sys.argv[1]; allowed=set(); pid=os.getpid()
while pid>1:
    allowed.add(pid)
    try: pid=int(pathlib.Path('/proc/%d/status'%pid).read_text().split('PPid:')[1].split()[0])
    except (OSError,ValueError,IndexError):break
found=[]
for p in pathlib.Path('/proc').iterdir():
    if not p.name.isdigit() or int(p.name) in allowed:continue
    try:
        exe=os.readlink(p/'exe'); cmd=(p/'cmdline').read_bytes().replace(b'\0',b' ').decode(errors='replace')
        if exe.startswith(root+'/') or root+'/source' in cmd or root+'/tmp' in cmd or root+'/san-tmp' in cmd:
            found.append({'pid':int(p.name),'exe':exe,'cmdline':cmd})
    except (OSError,PermissionError):pass
mounts=[l for l in pathlib.Path('/proc/mounts').read_text().splitlines() if root in l]
record={'root':root,'allowed_active_supervisors':sorted(allowed),'processes':found,'mounts':mounts,'idle':not(found or mounts)}
pathlib.Path(sys.argv[2]).write_text(json.dumps(record,indent=2)+'\n')
assert record['idle'], 'owned resource remains: retain evidence and stop further gates (no foreign cleanup)'
OWNED
}
run_gate normal-build 900 make -j8 all tests/faults/efsd tests/faults/fullwait-client
[ "$(cat "$EV/normal-build.exit")" = 0 ] || exit 1
sha256sum efsd efs-fuse efs-mgmt libefs.a tests/faults/efsd tests/faults/fullwait-client > "$EV/binary-sha256.txt"
./efsd --version > "$EV/efsd-version.txt" 2>&1
./efs-fuse --version > "$EV/fuse-version.txt" 2>&1
id > "$EV/launcher-identity.txt"
run_gate open-interface 900 bash -c 'make tests/test_open_interface && ./tests/test_open_interface'
for test in test_env_inventory test_client_memory test_k122_report_loop test_k170_drain_scratch test_k171_reclaim_count test_k171_report_wait test_k176_flush_park test_k38_stale_span_replay test_pressure_admission test_pressure_contention test_pressure_wait_budget test_put_pool_budget test_report_pressure test_report_snapshot_locks test_stale_recovery test_make_test_recipe test_write_privileges test_permission_metadata_question test_write_budget; do
    run_gate "native-$test" 900 python3 "tests/$test.py"
    owned_idle "native-$test" || exit 1
done
# Each command keeps the original runner's 900 s hard cleanup envelope. Catalogue
# soft observations are recorded, not changed; test-internal bounds remain intact.
for test in test_settings_listing test_k38_shared_chunk_pressure test_k176_full_store test_k211_append_beside test_k207_otrunc_writer test_k171_halted_leader_abandon; do
    owned_idle "before-$test" || exit 1
    run_gate "live-$test" 900 python3 "tests/$test.py"
    owned_idle "after-$test" || exit 1
done
for test in lost_take lost_report; do
    owned_idle "before-$test" || exit 1
    run_gate "live-$test" 900 python3 "scripts/evidence/k171/$test.py"
    owned_idle "after-$test" || exit 1
done
mkdir "$ROOT/san-tmp" "$EV/san" || exit 43
export EFS_QUAL_SOURCE=$REF EFS_REAL_CC=gcc
cat > "$ROOT/san-probe.c" <<'PROBE'
#include <pthread.h>
#include <stdlib.h>
static void *f(void *p) { return p; }
int main(void) { pthread_t t; void *p=malloc(8); if(!p)return 1; if(pthread_create(&t,0,f,p))return 2; pthread_join(t,0);free(p);return 0; }
PROBE
for mode in asan tsan; do
    export EFS_CC_MODE=$mode TMPDIR="$ROOT/san-tmp"
    export ASAN_OPTIONS=detect_leaks=1:abort_on_error=1 UBSAN_OPTIONS=halt_on_error=1:print_stacktrace=1 TSAN_OPTIONS=halt_on_error=1:exitcode=66
    for test in runtime-probe test_pressure_admission test_k171_reclaim_count test_k171_report_wait test_report_pressure test_k38_stale_span_replay; do
        mkdir "$EV/san/$mode-$test" || exit 43
        export EFS_QUAL_TEST=$test EFS_CC_PROOF_DIR="$EV/san/$mode-$test/proof" EFS_CC_PROOF_LOG="$EV/san/$mode-$test/cc.jsonl"
        export CC="$ROOT/cc-proof.py"
        if [ "$test" = runtime-probe ]; then
            run_gate "$mode-$test" 150 bash -c '"$CC" "$1" -pthread -o "$2" && "$2"' _ "$ROOT/san-probe.c" "$ROOT/$mode-probe"
        else
            run_gate "$mode-$test" 150 python3 "tests/$test.py"
        fi
        python3 - "$EFS_CC_PROOF_LOG" <<'CHECK_CC'
import json,pathlib,sys
p=pathlib.Path(sys.argv[1]); rows=[json.loads(l) for l in p.read_text().splitlines()]
assert rows and all(r['compiler_rc']==0 and r.get('verified') for r in rows), 'compiler failure or missing sanitizer proof'
assert any(r.get('executable') for r in rows), 'no actual sanitized executable compiled'
print('actual compiler/marker/runtime linkage proof PASS',len(rows))
CHECK_CC
        [ "$?" = 0 ] || failures=$((failures+1))
        if [ "$test" = runtime-probe ] && [ "$(cat "$EV/$mode-$test.exit")" != 0 ]; then
            printf 'NOTRUN: independent %s runtime probe failed; qualification incomplete, not PASS\n' "$mode" >> "$EV/runtime-limits.txt"
            exit 3
        fi
        owned_idle "$mode-$test" || exit 1
    done
done
export EFS_CC_MODE=asan EFS_QUAL_TEST=test_client_memory
mkdir "$EV/san/asan-test_client_memory" || exit 43
export CC="$ROOT/cc-proof.py" EFS_CC_PROOF_DIR="$EV/san/asan-test_client_memory/proof" EFS_CC_PROOF_LOG="$EV/san/asan-test_client_memory/cc.jsonl"
run_gate asan-client-memory 150 python3 tests/test_client_memory.py --sanitize
python3 - "$EFS_CC_PROOF_LOG" <<'CHECK_MEMORY_CC'
import json,pathlib,sys
rows=[json.loads(l) for l in pathlib.Path(sys.argv[1]).read_text().splitlines()]
assert rows and all(r['compiler_rc']==0 and r.get('verified') for r in rows)
assert any(r.get('executable') for r in rows)
print('client-memory actual ASan/UBSan compiler/marker/linkage proof PASS')
CHECK_MEMORY_CC
[ "$?" = 0 ] || failures=$((failures+1))
unset CC EFS_CC_MODE
export TMPDIR="$ROOT/tmp"
python3 - "$EV" <<'SCAN_LOGS'
import pathlib,re,sys
root=pathlib.Path(sys.argv[1]); bad=[]
for p in root.glob('*.log'):
    text=p.read_text(errors='replace')
    if re.search(r'ERROR: (?:AddressSanitizer|LeakSanitizer)|WARNING: ThreadSanitizer:|runtime error:',text):bad.append((p.name,'sanitizer report'))
    if re.search(r'(?:^|\s)(?:NOTRUN|SKIP)(?::|\s)',text):bad.append((p.name,'selected case unexecuted'))
(root/'report-classification.txt').write_text(repr(bad)+'\n')
assert not bad,bad
SCAN_LOGS
[ "$?" = 0 ] || failures=$((failures+1))
owned_idle final || exit 1
printf '%s\n' "$failures" > "$EV/mandatory-failures.txt"
find "$EV" -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > "$EV/SHA256SUMS"
# This is only the driver's owned-process/mount screen. Root must still obtain
# independent system/user process, mount and cgroup closure before another run.
[ "$failures" = 0 ]
