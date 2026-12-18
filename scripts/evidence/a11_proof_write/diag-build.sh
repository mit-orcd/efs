#!/usr/bin/env bash
set -euo pipefail
s=7255fc82bc37
l=/tmp/efs/logs/$s/a11_proof_write_1218
p="$HOME/efs/libfuse/3.18.3"
exec > "$l/diag-build.log" 2>&1
trap 'echo $? > "$l/diag-build.rc"' EXIT
for flavor in plain gate16 k365; do
    src="$HOME/efs/src/$s-a11w-plain"
    if [ "$flavor" != plain ]; then src="$HOME/efs/src/$s-a11w-k365"; fi
    cd "$src"
    if [ "$flavor" = k365 ]; then
        cp "$l/gate-source.c" src/client/write.c
        python3 - <<'PY'
from pathlib import Path
path = Path("src/client/write.c")
needle = "int completed = len >= 16u * 1024u && !was_complete && dcache_complete_range(e);"
source = path.read_text()
assert source.count(needle) == 2
path.write_text(source.replace(needle, "int completed = !was_complete && dcache_complete_range(e);"))
PY
    elif [ "$flavor" = gate16 ]; then
        cp src/client/write.c "$l/gate-source.c"
    fi
    cp src/client/write.c "$l/$flavor-write-backup.c"
    cp src/client/inode_rpc.c "$l/$flavor-rpc-backup.c"
    python3 "$l/instrument.py" "$flavor"
    make -j12 EFS_FUSE_PREFIX="$p" efs-fuse
    mkdir "/tmp/efs/bin/$s-a11w-$flavor-diag"
    install efs-fuse "/tmp/efs/bin/$s-a11w-$flavor-diag/"
    cp "$l/$flavor-write-backup.c" src/client/write.c
    cp "$l/$flavor-rpc-backup.c" src/client/inode_rpc.c
done
cp "$l/gate-source.c" src/client/write.c
sha256sum /tmp/efs/bin/$s-a11w-*-diag/*
