#!/bin/bash
# K386: tests/test_k122_same_chunk.py whole (1 s bound), one run at a time, trees alternating.
# Run on an fcstor server with one source tree per commit already unpacked in SRC/<commit>-k386:
#   bash whole.sh SLOT ROUNDS commit...     e.g.  bash whole.sh 09 3 de9775ccc 57bc0aaca ef174cf83
# Stores: /data1/SLOT/k386; mounts: /tmp/efs/mounts/k386; all trees use the same private libfuse.
set -u
slot=$1; rounds=$2; shift 2
D=/data1/$slot/k386; M=/tmp/efs/mounts/k386; R=/tmp/efs/runs/k386; SRC=/tmp/efs/src
mountpoint -q /data1/$slot && [ -w /data1/$slot ] || { echo "/data1/$slot not mounted and writable"; exit 1; }
mkdir -p $D $M $R
export EFS_FUSE_PREFIX=$HOME/efs/libfuse/3.18.3
export PKG_CONFIG_PATH=$EFS_FUSE_PREFIX/lib/pkgconfig LD_LIBRARY_PATH=$EFS_FUSE_PREFIX/lib
for c in "$@"; do
  cd $SRC/$c-k386 || exit 1
  # Trees before EFS_STORE_ROOT put the mounts inside the store directory: move the mounts only.
  grep -q EFS_STORE_ROOT tests/k33_daemons.py ||
    sed -i "s|self.path = c.dir / name\$|self.path = Path('$M') / f'{c.dir.parent.name}-{name}'|" tests/k33_daemons.py
  make -k -j16 all test-bins > $R/build-$c.log 2>&1; echo "$c build rc=$?"
done
for r in $(seq $rounds); do
  for c in "$@"; do
    cd $SRC/$c-k386; mkdir -p $D/t $D/stores
    load=$(cut -d' ' -f1-3 /proc/loadavg)
    TMPDIR=$D/t EFS_STORE_ROOT=$D/stores EFS_MOUNT_ROOT=$M timeout 900 python3 tests/test_k122_same_chunk.py whole > $R/$c-$r.log 2>&1 &
    p=$!
    if [ $r = 1 ]; then sleep 8; echo "$c paths: $(pgrep -af 'tests/faults/efsd|efs-fuse' | grep -o "$D[^ ]*/n1\|$M[^ ]*" | sort -u | tr '\n' ' ')"; fi
    wait $p; rc=$?
    echo "$c round $r rc=$rc load='$load' $(grep -E 'NOTRUN|^longest call' $R/$c-$r.log | tail -1)"
  done
done
echo WHOLE-DONE
