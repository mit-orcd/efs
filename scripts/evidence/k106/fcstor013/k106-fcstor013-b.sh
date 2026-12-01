#!/bin/bash
# k106-fcstor013-b.sh <dir>: base tar + <dir>/patch.gz -> <dir>/tree, blob check against <dir>/blobs.txt, own libfuse
# 3.16.2 prefix (its built-in helper path does not exist here, so it execs /usr/bin/fusermount3), build.
set -e
D=$1 F=$1/fuse2; mkdir -p $D/tree $F/lib/pkgconfig; cd $D/tree
tar -xzf "$HOME/efs-base-6ede10a1e.tar.gz"
gunzip -c ../patch.gz > ../patch.diff
GIT_CEILING_DIRECTORIES="$D" git apply --binary --whitespace=nowarn ../patch.diff
python3 -I - ../blobs.txt <<'PY'
import hashlib, os, sys
bad = n = 0
for line in open(sys.argv[1]):
    meta, path = line.rstrip('\n').split('\t', 1)
    mode, _, sha = meta.split()
    n += 1
    try:
        data = os.readlink(path).encode() if mode == '120000' else open(path, 'rb').read()
    except OSError:
        bad += 1; print('MISSING', path); continue
    if hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest() != sha:
        bad += 1; print('DIFF', path)
print('BLOBS', n, 'differ', bad)
sys.exit(1 if bad else 0)
PY
cp -a /home/erbmi1/w123-deps-20261108/libfuse/include $F/
cp -a /home/erbmi1/efs-artifacts/taskL-rdma-20261027/retained-deps/libfuse/lib64/libfuse3.so* $F/lib/
sed "s|^prefix=.*|prefix=$F|" /home/erbmi1/w123-deps-20261108/libfuse/lib/pkgconfig/fuse3.pc > $F/lib/pkgconfig/fuse3.pc
export EFS_FUSE_PREFIX=$F LD_LIBRARY_PATH=$F/lib
make -j24 all tests/faults/efsd > ../build.log 2>&1 || { grep -m8 error ../build.log; exit 1; }
echo "WARNINGS $(grep -c 'warning:' ../build.log)"
sha256sum efsd tests/faults/efsd efs-fuse efs-mgmt $F/lib/libfuse3.so.3.16.2; ldd efs-fuse | grep fuse; echo BUILD-DONE
