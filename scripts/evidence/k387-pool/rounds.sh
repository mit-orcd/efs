# On a shared mount host, in a screen: rounds.sh RUNDIR   (three alternating rounds; removes nothing)
# rounds.sh RUNDIR diag: 1029e4006ee3 with waiter.patch (copied into RUNDIR), a short proof-of-print run with a
# 32 MiB budget, then one run at the default budget.
R=$1
say() { echo "$*" >> $R/out; }; stop() { say "STOP: $*"; say DONE; exit 1; }
export PYTHONDONTWRITEBYTECODE=1 EFS_STORE_ROOT=$R/store TMPDIR=/tmp/efs/mounts/$(basename $R) PATH=$R/bin:$PATH EFS_EVIDENCE_PORTS=23400-23499
F=$HOME/efs/libfuse/3.18.3; export EFS_FUSE_PREFIX=$F LIBFUSE_PREFIX=$F LD_LIBRARY_PATH=$F/lib:$F/lib64
build() { # name ref
  git clone -q -b $2 $HOME/orcd/scratch/efs/efs-src.git $R/$1 && cd $R/$1 || stop "clone $1"
  if [ $1 = diag ]; then patch -s -p1 < $R/waiter.patch || stop patch; fi
  make -j8 FUSE_ROOTS=$F efs-fuse efsd efs-mgmt > $R/build-$1.log 2>&1 || stop "build $1"
  say "built $1 tree $(git rev-parse --short=12 'HEAD^{tree}') efs-fuse $(sha256sum efs-fuse | cut -c1-16)"
}
run() { # name label
  say "run $2 $(date +%T) load $(cut -d' ' -f1-3 /proc/loadavg)"
  timeout 1800 /usr/bin/python3 $R/count.py $R/$1 $2 > $R/count-$2.log 2>&1 < /dev/null
  say "run $2 rc=$? mounts left $(grep -c $TMPDIR /proc/mounts) $(grep '^{' $R/count-$2.log)"
}
if [ "$2" = diag ]; then
  build diag src/1029e4006ee3-tree
  EFS_DCACHE_HARD_BYTES=33554432 SECS=30 run diag proof-of-print
  run diag diag
else
  build 101 src/156e831bb7bd
  build f6 src/f6cfa91a1930-tree
  build head src/1029e4006ee3-tree
  n=0
  for a in 101 f6 head  f6 head 101  head 101 f6; do run $a r$((n / 3 + 1))-$a; n=$((n + 1)); done
fi
say DONE
