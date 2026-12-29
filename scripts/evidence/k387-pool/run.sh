# On a shared mount host, in a screen: run.sh RUNDIR   (builds with 8 jobs; removes nothing)
R=$1
say() { echo "$*" >> $R/out; }; stop() { say "STOP: $*"; say DONE; exit 1; }
export PYTHONDONTWRITEBYTECODE=1 EFS_STORE_ROOT=$R/store TMPDIR=/tmp/efs/mounts/$(basename $R) PATH=$R/bin:$PATH EFS_EVIDENCE_PORTS=23400-23499
F=$HOME/efs/libfuse/3.18.3; export EFS_FUSE_PREFIX=$F LIBFUSE_PREFIX=$F LD_LIBRARY_PATH=$F/lib:$F/lib64
for c in 156e831bb7bd f6cfa91a1930 71f6ff7dbf91 ee654bf496d1; do
  ref=src/$c-tree; [ $c = 156e831bb7bd ] && ref=src/$c
  git clone -q -b $ref $HOME/orcd/scratch/efs/efs-src.git $R/$c && cd $R/$c || stop "clone $c"
  make -j8 FUSE_ROOTS=$F efs-fuse efsd efs-mgmt > $R/build-$c.log 2>&1 || stop "build $c"
  say "built $c tree $(git rev-parse --short=12 'HEAD^{tree}') efs-fuse $(sha256sum efs-fuse | cut -c1-16)"
done
for c in 156e831bb7bd f6cfa91a1930 71f6ff7dbf91 ee654bf496d1; do
  say "arm $c $(date +%T) load $(cut -d' ' -f1-3 /proc/loadavg)"
  timeout 1500 /usr/bin/python3 $R/count.py $R/$c $c > $R/count-$c.log 2>&1 < /dev/null
  say "arm $c rc=$? mounts left $(grep -c $TMPDIR /proc/mounts) $(grep '^{' $R/count-$c.log)"
done
cd $R/ee654bf496d1 && make -j8 FUSE_ROOTS=$F libefs.a > $R/lib.log 2>&1
for t in test_get_integrity test_k387_checkout_order; do
  s=$(date +%s.%N); /usr/bin/python3 tests/$t.py > $R/$t.log 2>&1; rc=$?; say "unit $t rc=$rc $(echo "$(date +%s.%N) - $s" | bc) s"
done
say DONE
