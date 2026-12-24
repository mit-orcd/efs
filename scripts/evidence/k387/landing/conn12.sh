R=$HOME/orcd/scratch/efs/k387land; D=/data1/efs/runs/k387land
export EFS_FUSE_PREFIX=$HOME/efs/libfuse/3.18.3
exec </dev/null
for run in head:1:1 head:0:1 head:1:2 head:1:3 base:1:1; do
  IFS=: read a cap n <<< "$run"
  case $a in head) T=$HOME/orcd/scratch/efs/434bd8121c-k387;; base) T=$HOME/orcd/scratch/efs/9f247620a-k387base;; esac
  export TMPDIR=$D/conn12/$a-cap$cap-$n EFS_STORE_ROOT=$D/conn12/$a-cap$cap-$n; mkdir -p $TMPDIR; cd $T || exit 9
  t=$(date +%s); K387_CAP=$cap timeout 900 python3 scripts/evidence/k387/twelve_conn_cell.py > $TMPDIR/out.log 2>&1
  echo "== $a cap=$cap run $n rc=$? secs=$(($(date +%s)-t)) load=$(cut -d' ' -f1 /proc/loadavg)"; tail -5 $TMPDIR/out.log | cut -c1-600
done
echo DONE
