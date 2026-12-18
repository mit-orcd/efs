#!/usr/bin/env bash
set -euo pipefail
l=/tmp/efs/logs/7255fc82bc37/a11_proof_write_1218
a="$HOME/efs/src/7255fc82bc37-a11w-plain"
b="$HOME/efs/src/7255fc82bc37-a11w-k365"
p="$HOME/efs/libfuse/3.18.3"
trap 'echo $? > "$l/build.rc"' EXIT
exec > "$l/build.log" 2>&1
mkdir -p "$HOME/efs/src"
mkdir "$a" "$b"
tar -xzf "$l/source-build.tar.gz" -C "$a"
cd "$a"
make -j12 EFS_FUSE_PREFIX="$p" efsd efs-fuse efs-mgmt
cp -a "$a/." "$b/"
cd "$b"
printf '%s\n' 'ab5dd0f7a288b1d9f251263766f278c32e06b689bc4bb635571522ca7795ee9f  '"$l/k365.diff" | sha256sum -c -
git apply --check "$l/k365.diff"
git apply "$l/k365.diff"
make -j12 EFS_FUSE_PREFIX="$p" efs-fuse
for flavor in plain k365 gate16; do mkdir "/tmp/efs/bin/7255fc82bc37-a11w-$flavor"; done
install "$a"/{efsd,efs-fuse,efs-mgmt} "/tmp/efs/bin/7255fc82bc37-a11w-plain/"
install "$b/efs-fuse" "/tmp/efs/bin/7255fc82bc37-a11w-k365/"
python3 - <<'PY'
from pathlib import Path
path = Path("src/client/write.c")
text = path.read_text()
old = "int completed = !was_complete && dcache_complete_range(e);"
assert text.count(old) == 2
path.write_text(text.replace(old, "int completed = len >= 16u * 1024u && !was_complete && dcache_complete_range(e);"))
PY
diff -u "$a/src/client/write.c" "$b/src/client/write.c" > "$l/gate16.diff" || test "$?" = 1
make -j12 EFS_FUSE_PREFIX="$p" efs-fuse
install "$b/efs-fuse" "/tmp/efs/bin/7255fc82bc37-a11w-gate16/"
sha256sum /tmp/efs/bin/7255fc82bc37-a11w-*/*
