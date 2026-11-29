#!/bin/bash
set -eu
root=/tmp/efs-four-timeouts-20261122
out="$HOME/efs-artifacts/four-timeouts-20261122"
trap 'exit 143' TERM
trap 'rc=$?; printf "%s\n" "$rc" > "$out/build-resume.exit"' EXIT
exec > "$out/build-resume.log" 2>&1
test "$(cat /tmp/efs-four-timeouts-20261122.lock/owner)" = four-timeouts-20261122-5a0
export TMPDIR="$root/tmp"
export EFS_FUSE_PREFIX="$root/fuse-prefix"
export EFS_GIT_ID=5a0ecccca0db5ce0e1a6ccd5b2423d554833cb15 EFS_GIT_BRANCH=isolated-deployed-baseline EFS_GIT_DESCRIBE=5a0ecccca-isolated
cd "$root/source"
make -j2 efsd efs-fuse efs-mgmt
sha256sum efsd efs-fuse efs-mgmt > "$out/binaries.sha256"
uname -a > "$out/uname.txt"
gcc --version > "$out/compiler.txt"
