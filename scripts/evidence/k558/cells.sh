# K109 and one killed member on plain 0f4bacd310fa (the tree plain.sh built)
R=$HOME/orcd/scratch/efs/25ecba6e2925-k558gate; S=/data1/03/k558g-25ecba6e2925
export EFS_MOUNT_ROOT=/tmp/efs/mounts EFS_FUSE_PREFIX=$HOME/efs/libfuse/3.18.3
cd $R/plain || exit 1
python3 - <<'PY' || exit 1
from pathlib import Path
src = Path('tests/test_k106_halt_fsync_live.py').read_text()
a, b = 'c.procs[STOP].send_signal(signal.SIGSTOP)', 'c.procs[STOP].send_signal(signal.SIGCONT)\n        th.join'
assert src.count(a) == 1 and src.count(b) == 1
Path('tests/cell_killed.py').write_text(
    src.replace(a, "c.stop(STOP, signal.SIGKILL); print('  member killed', flush=True)").replace(b, 'pass\n        th.join'))
PY
for c in killed k109; do
  export TMPDIR=$S/p-$c EFS_STORE_ROOT=$S/p-$c; mkdir -p $TMPDIR; L=$TMPDIR/out.log
  if [ $c = killed ]; then K106_KEEP=1 K106_META=1 K106_QUOTA=16G timeout 600 python3 tests/cell_killed.py > $L 2>&1
  else timeout 600 python3 tests/test_k109_stalled_member_unmount.py $R/plain > $L 2>&1; fi
  echo "cell plain $c rc=$?"; grep -E "^K106|member killed|^K109|FAIL" $L | cut -c1-200
done
echo ALLDONE
