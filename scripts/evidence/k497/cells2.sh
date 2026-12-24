# K109 again with its logs kept, K106 a second time; head and base. usage: cells2.sh SLOT
D=$HOME/orcd/scratch/efs/67b4ba694-k497; SL=/data1/$1
findmnt $SL >/dev/null && test -w $SL || { echo "no writable $SL"; exit 1; }
count() { echo "  logs=$(find $1 -name "*.log" | wc -l) degraded lines=$(grep -rh "degraded acknowledgement, fragment" $1 | wc -l) suppressed=$(grep -rhoE "[0-9]+ more degraded" $1 | awk '{s+=$1} END{print s+0}') marks=$(grep -rhc "degraded mark ino" $1 | awk '{s+=$1} END{print s+0}')"
  grep -rhoE "degraded acknowledgement, fragment [0-9] for node [0-9]+" $1 | awk '{print $NF}' | sort | uniq -c | sed 's/^/  printed, by node:/'
  grep -rh "degraded acknowledgements at unmount\|could not be recorded" $1 | sed -E 's/^[^ ]+ //' | sort | uniq -c | sed 's/^/  /'; }
for t in head base; do
  cd $D/$t
  for cell in k109 k106b; do
    S=$SL/k497-cells/$t-$cell-keep; T=/tmp/efs/runs/k497-cells/$t-$cell-keep; M=/tmp/efs/mounts/k497-cells; mkdir -p $S $T $M
    export EFS_STORE_ROOT=$S EFS_MOUNT_ROOT=$M TMPDIR=$T EFS_EVIDENCE_PORTS=19760-19799
    : > $D/$t-$cell-keep.cell
    if [ $cell = k109 ]; then
      for a in "--runs 3 --refused 1" "--park --runs 1" "--sigstop --runs 1" "--silent2"; do
        timeout 600 python3 -u tests/live/k109_stalled_member_unmount.py $a --keep >> $D/$t-$cell-keep.cell 2>&1; echo "$t $cell [$a] rc=$?"; done
    else
      K106_QUOTA=16G K106_KEEP=1 timeout 900 python3 -u tests/test_k106_halt_fsync_live.py >> $D/$t-$cell-keep.cell 2>&1; echo "$t $cell rc=$?"; grep "K106 halt" $D/$t-$cell-keep.cell | cut -c1-90
    fi
    count $S; [ $T != $S ] && find $T -name "*.log" | wc -l | sed 's/^/  logs under TMPDIR=/'
  done
done
echo CELLS-DONE
