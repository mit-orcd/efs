#!/usr/bin/env bash
set -euo pipefail
s=7255fc82bc37
l=/tmp/efs/logs/$s/a11_proof_write_1218
src="$HOME/efs/src/$s-a11w-k365"
p="$HOME/efs/libfuse/3.18.3"
trap 'echo $? > "$l/fault-build.rc"' EXIT
exec > "$l/fault-build.log" 2>&1
cd "$src"
make clean
cp "$HOME/efs/src/$s-a11w-plain/src/client/write.c" src/client/write.c
cp "$HOME/efs/src/$s-a11w-plain/src/client/inode_rpc.c" src/client/inode_rpc.c
make -j12 EFS_FAULTS=1 EFS_FUSE_PREFIX="$p" efsd
mkdir "/tmp/efs/bin/$s-a11w-fault"
install efsd "/tmp/efs/bin/$s-a11w-fault/"
sha256sum "/tmp/efs/bin/$s-a11w-fault/efsd"
