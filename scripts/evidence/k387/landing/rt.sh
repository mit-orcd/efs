R=$HOME/orcd/scratch/efs/k387land; D=/data1/efs/runs/k387land
export EFS_FUSE_PREFIX=$HOME/efs/libfuse/3.18.3
exec </dev/null
for run in base:1 head:1 head:2 base:2 base:3 head:3; do
  IFS=: read a n <<< "$run"
  case $a in head) T=$HOME/orcd/scratch/efs/434bd8121c-rt2;; base) T=$HOME/orcd/scratch/efs/9f247620a-rt2;; esac
  export TMPDIR=$D/rt/$a-$n EFS_STORE_ROOT=$D/rt/$a-$n; mkdir -p $TMPDIR; cd $T || exit 9
  t=$(date +%s); K387_MOUNTS=12 timeout 900 python3 scripts/evidence/k387/limit_restart_cell.py $a $n $TMPDIR/out > $TMPDIR/out.log 2>&1
  echo "== $a round $n rc=$? secs=$(($(date +%s)-t)) load=$(cut -d' ' -f1 /proc/loadavg)"; grep -a "RL CELL\|Error\|close failed" $TMPDIR/out.log | head -5 | cut -c1-900
done
echo DONE
