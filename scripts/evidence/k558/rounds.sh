# K106 frozen member, head and base alternating, alone: is head's 5.58 s stat the change or the draw?
R=$HOME/orcd/scratch/efs/25ecba6e2925-k558gate; S=/data1/03/k558g-25ecba6e2925
export EFS_MOUNT_ROOT=/tmp/efs/mounts EFS_FUSE_PREFIX=$HOME/efs/libfuse/3.18.3
for r in 1 2 3 4 5 6 7 8; do
  [ $((r % 2)) = 1 ] && arms="head base" || arms="base head"
  for a in $arms; do
    cd $R/$a; export TMPDIR=$S/$a-k106-r$r EFS_STORE_ROOT=$S/$a-k106-r$r; mkdir -p $TMPDIR
    K106_KEEP=1 K106_META=1 K106_QUOTA=16G timeout 600 python3 tests/test_k106_halt_fsync_live.py > $TMPDIR/out.log 2>&1
    echo "round $r $a rc=$? $(grep -o '^K106 halt fsync: [0-9]* ops, [0-9]* errors, longest [a-z_]* [0-9.]* s' $TMPDIR/out.log | cut -d: -f2) | $(grep -o '^K106 stat.*' $TMPDIR/out.log)"
  done
done
echo ALLDONE
