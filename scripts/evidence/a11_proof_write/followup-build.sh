#!/usr/bin/env bash
set -euo pipefail
s=7255fc82bc37
l=/tmp/efs/logs/$s/a11_proof_write_1218
stock="$HOME/efs/src/$s-a11w-plain"
scratch="$HOME/efs/src/$s-a11w-k365"
p="$HOME/efs/libfuse/3.18.3"
trap 'echo $? > "$l/followup-build.rc"' EXIT
exec > "$l/followup-build.log" 2>&1
test -d "$scratch"
cd "$scratch"
make clean
cp -a "$stock/." "$scratch/"
for flavor in plain k365 gate16; do
    case "$flavor" in
        plain) basis="$stock/src/client/write.c" ;;
        k365) basis="$l/k365-write-backup.c" ;;
        gate16) basis="$l/gate-source.c" ;;
    esac
    cp "$basis" src/client/write.c
    cp "$stock/src/client/inode_rpc.c" src/client/inode_rpc.c
    python3 "$l/variants.py" uncapped
    python3 "$l/instrument.py" "$flavor"
    make -j12 EFS_FUSE_PREFIX="$p" efs-fuse
    mkdir "/tmp/efs/bin/$s-a11w-$flavor-uncapped"
    install efs-fuse "/tmp/efs/bin/$s-a11w-$flavor-uncapped/"
done
cp "$l/k365-write-backup.c" src/client/write.c
cp "$stock/src/client/inode_rpc.c" src/client/inode_rpc.c
python3 "$l/variants.py" largest
cp src/client/write.c "$l/largest-source.c"
make -j12 EFS_FUSE_PREFIX="$p" efs-fuse
mkdir "/tmp/efs/bin/$s-a11w-largest"
install efs-fuse "/tmp/efs/bin/$s-a11w-largest/"
python3 "$l/instrument.py" largest
make -j12 EFS_FUSE_PREFIX="$p" efs-fuse
mkdir "/tmp/efs/bin/$s-a11w-largest-diag"
install efs-fuse "/tmp/efs/bin/$s-a11w-largest-diag/"
sha256sum /tmp/efs/bin/$s-a11w-*-uncapped/efs-fuse /tmp/efs/bin/$s-a11w-largest*/efs-fuse
sha256sum "$l/largest-source.c"
