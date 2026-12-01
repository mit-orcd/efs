#!/bin/sh
# build.sh RUNDIR [TREES]: build each named tree (default "devel k148") under RUNDIR from
# $HOME/efs-base-6ede10a1e.tar.gz plus RUNDIR/in/TREE.patch.gz. The forced table: devel is 6ede10a1e..9a5b886d7 (no
# early recovery), k148 is 6ede10a1e..f3c7dc089 (the early recovery). The fix: parent 8deeff639, fix 3deb03580.
# Each patch is made with:
#   git diff --binary 6ede10a1e <commit> -- . ':!graphify-out' | gzip -9
# and a private copy of libfuse under RUNDIR/fuse. RUNDIR/env then sets what run.sh needs.
R=$1; D=$R/fuse
mkdir -p $D/lib64/pkgconfig $R/tmp $R/out
cp -a $HOME/efs-deps/libfuse/include $D/; cp -a $HOME/efs-deps/libfuse/lib64/libfuse3.so* $D/lib64/
sed "s|^prefix=.*|prefix=$D|; s|^libdir=.*|libdir=\${prefix}/lib64|" $HOME/efs-deps/libfuse/lib64/pkgconfig/fuse3.pc > $D/lib64/pkgconfig/fuse3.pc
echo "export EFS_FUSE_PREFIX=$D PKG_CONFIG_PATH=$D/lib64/pkgconfig LD_LIBRARY_PATH=$D/lib64 TMPDIR=$R/tmp" > $R/env
. $R/env
for t in ${2:-devel k148}; do
  mkdir -p $R/$t && tar -xzf $HOME/efs-base-6ede10a1e.tar.gz -C $R/$t && cd $R/$t || exit 1
  zcat $R/in/$t.patch.gz | git apply --binary -p1 || exit 1
  make -j20 all tests/faults/efsd libefs.a > $R/out/build-$t.log 2>&1 || { echo "$t build failed"; exit 1; }
  echo "$t: faults efsd $(sha256sum tests/faults/efsd | cut -c1-16) efs-fuse $(sha256sum efs-fuse | cut -c1-16) raft_host.c $(sha256sum src/server/raft_host.c | cut -c1-16) warnings $(grep -c 'warning:' $R/out/build-$t.log)"
done
