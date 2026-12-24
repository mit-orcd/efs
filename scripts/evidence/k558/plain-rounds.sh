# plain 0f4bacd310fa beside plain base fc76d414e1eb, 8 alternating rounds of the frozen-member K106 cell, alone
R=$HOME/orcd/scratch/efs/25ecba6e2925-k558gate; S=/data1/03/k558g-25ecba6e2925
export EFS_MOUNT_ROOT=/tmp/efs/mounts EFS_FUSE_PREFIX=$HOME/efs/libfuse/3.18.3
while ! grep -q '^ALLDONE' $R/diag.out; do grep -q '^build failed' $R/diag.out && break; sleep 20; done
mkdir $R/plain && git -C $HOME/orcd/scratch/efs/efs-src.git archive 0f4bacd310fa | tar -x -C $R/plain || exit 1
cd $R/plain && nice make -j16 all tests/faults/efsd tests/faults/fullwait-client > build.log 2>&1 || { echo build failed; echo ALLDONE; exit 1; }
python3 tests/test_k558_replay_close.py > unit.log 2>&1; echo "unit rc=$? $(grep -c . unit.log) lines"; grep -a 'fsync rc\|close rc\|reads\|mutant' unit.log | cut -c1-100
for r in 1 2 3 4 5 6 7 8; do
  [ $((r % 2)) = 1 ] && arms="plain base" || arms="base plain"
  for a in $arms; do
    cd $R/$a; export TMPDIR=$S/p-$a-r$r EFS_STORE_ROOT=$S/p-$a-r$r; mkdir -p $TMPDIR
    s=$(date -u +%T)
    K106_KEEP=1 K106_META=1 K106_QUOTA=16G timeout 600 python3 tests/test_k106_halt_fsync_live.py > $TMPDIR/out.log 2>&1
    rc=$?
    python3 - $(sed -n 's/.*, work //p' $TMPDIR/out.log | tail -1) <<PY
import json,sys
ops=[json.loads(l) for l in open(sys.argv[1]+'/ops.jsonl')]
m=lambda k:max((o[3] for o in ops if o[1]==k),default=0); n=lambda k:sum(o[3]>5 for o in ops if o[1]==k)
print('r$r $a rc=$rc utc=$s errors=%d stat max=%.3f over5=%d fsync max=%.3f over5=%d'%(sum(bool(o[4]) for o in ops),m('stat'),n('stat'),m('fsync'),n('fsync')))
PY
  done
done
echo ALLDONE
