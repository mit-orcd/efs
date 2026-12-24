# usage: bash cells.sh </dev/null  (on a host, under a hold). Alternates arms; keeps every work directory.
R=$HOME/orcd/scratch/efs/k387land; D=/data1/efs/runs/k387land
export EFS_FUSE_PREFIX=$HOME/efs/libfuse/3.18.3
exec </dev/null
for round in 1 2 3; do
  if [ $((round % 2)) = 1 ]; then arms="head base"; else arms="base head"; fi
  for a in $arms; do
    case $a in head) T=$HOME/orcd/scratch/efs/434bd8121c-k387;; base) T=$HOME/orcd/scratch/efs/9f247620a-k387base;; esac
    cd $T || exit 9
    for cell in frozen killed stalled; do
      export TMPDIR=$D/cells/$a-r$round-$cell EFS_STORE_ROOT=$D/cells/$a-r$round-$cell; mkdir -p $TMPDIR
      L=$TMPDIR/out.log; t=$(date +%s)
      case $cell in
        frozen) K106_KEEP=1 K106_HOLD=60 K106_META=1 K106_TRUNC=1 K106_QUOTA=16G timeout 600 python3 tests/cell_frozen.py > $L 2>&1;;
        killed) K106_KEEP=1 K106_META=1 K106_QUOTA=16G timeout 600 python3 tests/cell_killed.py > $L 2>&1;;
        stalled) timeout 600 python3 tests/test_k109_stalled_member_unmount.py $T > $L 2>&1;;
      esac
      rc=$?
      echo "== round $round arm $a cell $cell rc=$rc secs=$(($(date +%s)-t)) load=$(cut -d' ' -f1 /proc/loadavg)"
      grep -E "^K106 halt|slowest:|error thread|client log:|member killed|^K109|Error" $L | head -14 | cut -c1-260
      if [ $cell != stalled ]; then
        W=$(sed -n 's/.*, work //p' $L | tail -1)
        M=$(ls $TMPDIR/c-*/mnt*.log)
        echo "  work=$W degraded_lines=$(cat $M 2>/dev/null | grep -c 'degraded acknowledgement, fragment') suppressed=$(cat $M 2>/dev/null | sed -n 's/.* \([0-9]*\) more degraded ack.*/\1/p' | paste -sd+ | bc) marked_down=$(cat $M 2>/dev/null | grep 'marked down' | grep -vc 'not marked down') away=$(cat $M 2>/dev/null | grep -c away)"
        cat $M 2>/dev/null | grep -E "at unmount|node-dial-silent|node-waiter-cut|node-full" | head -6 | cut -c1-220
        if [ $cell = frozen ]; then echo "  truncate/fallocate ops: $(grep -c '"truncate"' $W/ops.jsonl) / $(grep -c '"fallocate"' $W/ops.jsonl)"; fi
      fi
    done
  done
done
echo DONE
