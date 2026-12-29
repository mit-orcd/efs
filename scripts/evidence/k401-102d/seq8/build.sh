# On a build host: build.sh BUILDDIR BASEBUILDS   (BUILDDIR holds the three patches; BASEBUILDS holds base/ with
# efsd, efs-mgmt, tests, or "-" to build it from f6cfa91a19 here). H = 1772741ec1 + counters.patch; A = H + a.patch;
# AB = A + ab.patch. Removes nothing.
B=$1 F=$HOME/efs/libfuse/3.18.3
export EFS_FUSE_PREFIX=$F LIBFUSE_PREFIX=$F LD_LIBRARY_PATH=$F/lib:$F/lib64 PYTHONDONTWRITEBYTECODE=1
patches=""
for a in H:counters A:a AB:ab; do
  n=${a%:*}; patches="$patches ${a#*:}"
  git clone -q -b src/1772741ec14a-tree $HOME/orcd/scratch/efs/efs-src.git $B/$n || exit 1
  cd $B/$n || exit 1
  for p in $patches; do patch -s -p1 < $B/$p.patch || exit 1; done
  make -j8 FUSE_ROOTS=$F efs-fuse > $B/build-$n.log 2>&1 || exit 1
  echo "built $n $(sha256sum efs-fuse | cut -c1-16)"
done
if [ "$2" = - ]; then
  git clone -q -b src/f6cfa91a1930-tree $HOME/orcd/scratch/efs/efs-src.git $B/base && cd $B/base || exit 1
  make -j8 FUSE_ROOTS=$F efs-fuse efsd efs-mgmt > $B/build-base.log 2>&1 || exit 1
fi
python3 - $B/H/scripts/evidence/k401/cells.c $B/cells.c <<'PY'
import sys
s = open(sys.argv[1]).read()
for a, b in (('if (strcmp(mode, "seq") && strcmp(mode, "shuffle"))', 'if (strcmp(mode, "seq") && strcmp(mode, "shuffle") && strcmp(mode, "rand"))'),
             ('? 8 * CHUNK : CHUNK;', '? 8 * CHUNK : block;'), ('((span - len) / CHUNK) * CHUNK;', '((span - len) / len) * len;')):
    assert s.count(a) == 1, a
    s = s.replace(a, b)
open(sys.argv[2], 'w').write(s)
PY
cc -O2 -Wall -Wextra -Werror -pthread $B/cells.c -o $B/cells || exit 1
mkdir -p $B/head && cp $B/H/efs-fuse $B/head/ || exit 1  # netlaunch.sh takes head/ too
[ "$2" = - ] || { mkdir -p $B/base && cp -r $2/base/efs-fuse $2/base/efsd $2/base/efs-mgmt $2/base/tests $B/base/; } || exit 1
echo BUILT
