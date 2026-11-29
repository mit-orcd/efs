#!/bin/bash
set -euC
root=/tmp/efs-four-timeouts-20261122
out="$HOME/efs-artifacts/four-timeouts-20261122"
source_id=5a0ecccca0db5ce0e1a6ccd5b2423d554833cb15
# Admission is read-only. Never truncate the historical build-resume receipts.
test "$(cat /tmp/efs-four-timeouts-20261122.lock/owner)" = four-timeouts-20261122-5a0
test -d "$out"
test -d "$root/tmp"
test -d "$root/fuse-prefix"
test -f "$root/source/Makefile"
test "$(git -C "$root/source" rev-parse HEAD)" = "$source_id"
test -z "$(git -C "$root/source" status --porcelain --untracked-files=normal)"
# Atomic reservation refuses reuse, including a symlink or an interrupted run.
out="$out/build-reproduction"
mkdir -- "$out"
trap 'exit 143' TERM
trap 'rc=$?; printf "%s\n" "$rc" > "$out/build-resume.exit"' EXIT
exec > "$out/build-resume.log" 2>&1
export TMPDIR="$root/tmp"
export EFS_FUSE_PREFIX="$root/fuse-prefix"
export EFS_GIT_ID="$source_id" EFS_GIT_BRANCH=isolated-deployed-baseline EFS_GIT_DESCRIBE=5a0ecccca-isolated
cd "$root/source"
make -j2 efsd efs-fuse efs-mgmt
sha256sum efsd efs-fuse efs-mgmt > "$out/binaries.sha256"
uname -a > "$out/uname.txt"
gcc --version > "$out/compiler.txt"
