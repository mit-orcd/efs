#!/bin/bash
# build one tree and measure fragment PUT bytes per byte written through a mount (k96-mount-puts.py).
# In $W: mp.gz (git diff --binary 6ede10a1e <commit> | gzip -9) and k96-mount-puts.py.
W=${W:-/tmp/efs-gate-k96-mp}; cd $W || exit 2
export EFS_FUSE_PREFIX=$HOME/efs-deps/libfuse
libdir=$EFS_FUSE_PREFIX/lib64; [ -d $libdir/pkgconfig ] || libdir=$EFS_FUSE_PREFIX/lib
export PKG_CONFIG_PATH=$libdir/pkgconfig LD_LIBRARY_PATH=$libdir
FL="$(pkg-config --libs fuse3) -Wl,-rpath,$libdir"
mkdir -p tree log tmp && tar -xzf $HOME/efs-base-6ede10a1e.tar.gz -C tree || exit 2
(cd tree && zcat ../mp.gz | git apply --binary -p1) > log/apply.log 2>&1 || { echo apply-failed; exit 2; }
(cd tree && make -j24 FUSE_LIBS="$FL" efsd efs-fuse efs-mgmt > ../log/build.log 2>&1) || { echo build-failed; exit 2; }
TMPDIR=$W/tmp setpriv --pdeathsig KILL unshare -rnmpf --mount-proc --propagation slave --kill-child sh -c 'ip link set lo up && timeout 900 python3 -u k96-mount-puts.py tree; exit $?'
echo "exit=$?"
