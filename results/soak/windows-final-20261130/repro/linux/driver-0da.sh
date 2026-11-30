#!/bin/bash
set -uo pipefail
ROOT=/tmp/efs-winperm-final-0da6848f1d0f-fcstor008-a1
EV=/home/erbmi1/efs-artifacts/windows-permission-final-20261130/0da6848f1d0f-fcstor008-a1
REF=0da6848f1d0fb502c4378e2c1dc4b3bb69734395
[ "$(cat "$ROOT/OWNER_SOURCE")" = "$REF" ] || exit 42
[ ! -e "$ROOT/source" ] && [ ! -e "$ROOT/deps" ] && [ ! -e "$EV/driver.start.utc" ] || exit 43
finish() { rc=$?; printf '%s\n' "$rc" > "$EV/driver.exit"; date -u +%FT%TZ > "$EV/driver.end.utc"; exit "$rc"; }
trap finish EXIT
date -u +%FT%TZ > "$EV/driver.start.utc"
printf '%s  %s\n' 43f7900cf2161bcf5ebbfb37d4e4a589ab6b05087b8518a87417b3dcb7f7fa5d "$ROOT/source.tar.gz" | sha256sum -c - || exit 45
mkdir "$ROOT/source" "$ROOT/deps" "$ROOT/tmp" || exit 46
tar -xzf "$ROOT/source.tar.gz" -C "$ROOT/source" || exit 46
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
export EFS_GIT_ID=$REF EFS_GIT_BRANCH=agent/windows-final-integration-20261130 EFS_GIT_DESCRIBE=${REF:0:12}
export EFS_BUILD_TIME=$(date -u +%FT%TZ) EFS_BUILD_JOBS=8 EFS_TEST_JOBS=8 EFS_TEST_TARGET=test-all
printf '%s\n' "$REF" > "$EV/source.commit"
printf '%s\n' "$EFS_BUILD_TIME" > "$EV/build.utc"
gcc --version > "$EV/compiler.txt"
cd "$ROOT/source" || exit 51
date -u +%FT%TZ > "$EV/build.start.utc"
timeout -k30 900 make -j8 all > "$EV/build.log" 2>&1
rc=$?; printf '%s\n' "$rc" > "$EV/build.exit"; date -u +%FT%TZ > "$EV/build.end.utc"
[ "$rc" = 0 ] || exit "$rc"
sha256sum efsd efs-fuse efs-mgmt libefs.a > "$EV/binary-sha256.txt"
./efsd --version > "$EV/efsd-version.txt" 2>&1
./efs-fuse --version > "$EV/fuse-version.txt" 2>&1
date -u +%FT%TZ > "$EV/open-interface.start.utc"
timeout -k30 120 bash -c 'make tests/test_open_interface && ./tests/test_open_interface' > "$EV/open-interface.log" 2>&1
rc=$?; printf '%s\n' "$rc" > "$EV/open-interface.exit"; date -u +%FT%TZ > "$EV/open-interface.end.utc"
[ "$rc" = 0 ] || exit "$rc"
failures=0
run_gate() {
    name=$1; bound=$2; shift 2
    date -u +%FT%TZ > "$EV/$name.start.utc"
    timeout -k30 "$bound" "$@" > "$EV/$name.log" 2>&1
    result=$?
    printf '%s\n' "$result" > "$EV/$name.exit"
    date -u +%FT%TZ > "$EV/$name.end.utc"
    [ "$result" = 0 ] || failures=$((failures+1))
}
run_gate gnu-version 30 du --version
run_gate guard 120 python3 tests/test_soak_store_usage.py
run_gate guard-optimized 120 python3 -O tests/test_soak_store_usage.py
run_gate normal-test-all 5400 bash scripts/make_test_summary.sh
for file in build.log summary.txt progress.txt timings.tsv cmds.txt; do
    [ ! -f "$file" ] || cp "$file" "$EV/normal-$file"
done
if [ -d tmp ]; then
    find tmp -maxdepth 1 -name 'fail-*.log' -exec cp '{}' "$EV/" ';' || failures=$((failures+1))
fi
cat > "$ROOT/san-campaign.sh" <<'SAN_CAMPAIGN'
#!/bin/bash
set -euo pipefail
ROOT=/tmp/efs-winperm-final-0da6848f1d0f-fcstor008-a1
EV=/home/erbmi1/efs-artifacts/windows-permission-final-20261130/0da6848f1d0f-fcstor008-a1
mkdir "$ROOT/asan-source" "$ROOT/asan-tmp" "$EV/asan" || exit 43
tar -xzf "$ROOT/source.tar.gz" -C "$ROOT/asan-source"
export TMPDIR="$ROOT/asan-tmp"
cd "$ROOT/asan-source"
SAN_CFLAGS='-fsanitize=address,undefined -fno-omit-frame-pointer -march=x86-64-v3 -mtune=generic'
SAN_LDFLAGS='-lpthread -lm -ldl -libverbs -fsanitize=address,undefined'
date -u +%FT%TZ > "$EV/asan/build.start.utc"
set +e
timeout -k30 900 make -j8 EXTRA_DEFS="$SAN_CFLAGS" LDFLAGS="$SAN_LDFLAGS" test-bins tests/faults/efsd > "$EV/asan/build.log" 2>&1
rc=$?
set -e
printf '%s\n' "$rc" > "$EV/asan/build.exit"
date -u +%FT%TZ > "$EV/asan/build.end.utc"
[ "$rc" = 0 ] || exit "$rc"
for binary in efsd efs-fuse efs-mgmt tests/faults/efsd tests/test_meta_apply tests/test_append_transaction tests/test_pub_stage tests/test_k211_pin_claim; do
    safe=${binary//\//_}
    nm "$binary" > "$EV/asan/$safe.nm"
    ldd "$binary" > "$EV/asan/$safe.ldd"
    grep -q __asan_init "$EV/asan/$safe.nm"
    grep -q libasan "$EV/asan/$safe.ldd"
    grep -q libubsan "$EV/asan/$safe.ldd"
    sha256sum "$binary" >> "$EV/asan/binary-sha256.txt"
done
cat > "$EV/asan/selected-list.txt" <<'SAN_LIST'
meta_apply|tests/test_meta_apply
append_transaction|tests/test_append_transaction
k165_report_wait|tests/test_k165_report_wait.py
k205_forward_cut_live|tests/test_k205_forward_cut.py
pub_stage|./tests/test_pub_stage
k211_pin_claim|./tests/test_k211_pin_claim
k205_prepare_stopped|tests/test_k205_prepare_stopped.py
SAN_LIST
sha256sum tests/sanitizer_check.sh "$EV/asan/selected-list.txt" > "$EV/asan/runner-list-sha256.txt"
set +e
EFS_SAN_LIST="$EV/asan/selected-list.txt" EFS_SAN_TIMEOUT=150 EFS_SAN_LOGDIR="$EV/asan/reports" EFS_SAN_JOBS=8 bash tests/sanitizer_check.sh asan > "$EV/asan/campaign.log" 2>&1
rc=$?
set -e
printf '%s\n' "$rc" > "$EV/asan/campaign.exit"
[ "$rc" = 0 ] || exit "$rc"
[ "$(grep -c '^PASS ' "$EV/asan/campaign.log")" = 7 ]
grep -q '^VERDICT: PASS (7 run, 0 failed,' "$EV/asan/campaign.log"
if grep -R -n -E 'NOTRUN|SKIP' "$EV/asan/reports"/*.out "$EV/asan/campaign.log" > "$EV/asan/unexecuted-check.txt"; then
    printf '%s\n' 'FAIL: selected entry did not execute' >&2
    exit 1
fi
SAN_CAMPAIGN
run_gate asan-selected-campaign 2400 bash "$ROOT/san-campaign.sh"
printf '%s\n' "$failures" > "$EV/mandatory-failures.txt"
find "$EV" -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > "$EV/SHA256SUMS"
[ "$failures" = 0 ]
