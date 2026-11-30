#!/bin/bash
# Stage 2 readiness shake-out, build step: SRC and FAULTS from the ORCD base archive plus a gzipped `git diff`.
# Needs /tmp/efs-stage2-work/patch.gz (`git diff --binary 6ede10a1e SHA | gzip -9`). Usage: build.sh SHA9. Nothing is qualified.
set -euo pipefail  # a failed build inside the loop must not reach BUILD-DONE through tee
SHA=$1
W=/tmp/efs-stage2-work D=/tmp/efs-stage2-work/fuse L=$HOME/efs-deps/libfuse
mkdir -p $D/lib64/pkgconfig  # private libfuse: the shared fuse3.pc names a prefix that does not exist on every host
cp -a $L/include $D/
cp -a $L/lib64/libfuse3.so* $D/lib64/
sed "s|^prefix=.*|prefix=$D|; s|^libdir=.*|libdir=\${prefix}/lib64|" $L/lib64/pkgconfig/fuse3.pc > $D/lib64/pkgconfig/fuse3.pc
export EFS_FUSE_PREFIX=$D PKG_CONFIG_PATH=$D/lib64/pkgconfig LD_LIBRARY_PATH=$D/lib64
export EFS_GIT_ID=$SHA EFS_GIT_DESCRIBE=$SHA EFS_GIT_BRANCH=candidate
bins="all efsd efs-fuse efs-mgmt tests/faults/efsd tests/faults/symlink-replay-client tests/faults/fullwait-client"
for d in src faults; do
  T=/tmp/efs-stage2-$d
  mkdir $T
  tar -xzf $HOME/efs-base-6ede10a1e.tar.gz -C $T
  (cd $T && gzip -dc $W/patch.gz | git apply --binary -p1)
  f=; [ $d = faults ] && f=EFS_FAULTS=1
  (cd $T && make $f -j24 $bins) > $W/build-$d.log 2>&1 || { echo "BUILD-FAILED $d"; tail -30 $W/build-$d.log; exit 1; }
  $T/efsd --version
  (cd $T && sha256sum efsd efs-fuse efs-mgmt tests/faults/efsd tests/faults/symlink-replay-client tests/faults/fullwait-client)
done | tee $W/identity.txt
echo BUILD-DONE
