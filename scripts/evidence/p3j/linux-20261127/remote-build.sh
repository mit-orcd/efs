#!/bin/bash
set -u
R="$HOME/efs-p3j-live-20261127-bc6c8c0bc"
A="$HOME/efs-artifacts/p3j-live-20261127-bc6c8c0bc"
trap 'rc=$?; printf "%s\n" "$rc" > "$A/build-session.exit"' EXIT
exec >"$A/build-session.log" 2>&1
cd "$R/source" || exit 2
export TMPDIR="$R/tmp"
mkdir -p "$TMPDIR" "$A/capture"
date -Is; hostname; uptime; cc --version; python3 --version
python3 scripts/evidence/p3j/private/instrument.py --dest "$R/private" >"$A/materialize.log" 2>&1 || exit 3
python3 scripts/evidence/p3j/private/control.py --out "$A/native" >"$A/native.log" 2>&1; echo $? >"$A/native.exit"
EFS_TEST_CFLAGS='-O1 -g -fsanitize=address,undefined -fno-omit-frame-pointer' python3 scripts/evidence/p3j/private/control.py --out "$A/asan" >"$A/asan.log" 2>&1; echo $? >"$A/asan.exit"
EFS_TEST_CFLAGS='-O1 -g -fsanitize=thread' python3 scripts/evidence/p3j/private/control.py --out "$A/tsan" >"$A/tsan.log" 2>&1; echo $? >"$A/tsan.exit"
python3 tests/test_p3j_private.py >"$A/tests.log" 2>&1; echo $? >"$A/tests.exit"
BID=bc6c8c0bc3e605325c226d8f49475af84b702905
BTIME=$(date -u +%Y-%m-%dT%H:%M:%SZ)
printf '%s\n' "$BTIME" > "$A/build-time.txt"
timeout 600 make -j2 efsd efs-fuse efs-mgmt "EFS_GIT_ID=$BID" "EFS_GIT_DESCRIBE=p3j-linux-$BID" EFS_GIT_BRANCH=p3j-private-leader-producer "EFS_BUILD_TIME=$BTIME" >"$A/build-normal.log" 2>&1
rc=$?;echo "$rc" >"$A/build-normal.exit";[ "$rc" -eq 0 ] || exit 4
cd "$R/private" || exit 5
timeout 600 make -j2 efsd "EFS_GIT_ID=$BID-private-p3j" "EFS_GIT_DESCRIBE=p3j-private-$BID" EFS_GIT_BRANCH=p3j-private-leader-producer "EFS_BUILD_TIME=$BTIME" "EXTRA_DEFS=-DEFS_PRIVATE_P3J_OUTPUT='\"$A/capture/leader\"'" >"$A/build-private.log" 2>&1
rc=$?;echo "$rc" >"$A/build-private.exit";[ "$rc" -eq 0 ] || exit 6
cp "$R/source/efs-fuse" "$R/source/efs-mgmt" "$R/private/"
cp p3j-source.json "$A/private-source.json"
sha256sum "$R/source/efsd" "$R/source/efs-fuse" "$R/source/efs-mgmt" "$R/private/efsd" >"$A/binary-SHA256SUMS"
ldd "$R/private/efsd" >"$A/private-ldd.txt"
date -Is; uptime
