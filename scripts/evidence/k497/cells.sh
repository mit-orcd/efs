# usage: D=DIR cells.sh SLOT   (member-fault cells, head and base trees, on a client host)
D=${D:?directory holding built trees head/ and base/}; SL=/data1/$1
findmnt $SL >/dev/null || { echo "no volume $SL"; exit 1; }; test -w $SL || { echo "$SL not writable"; exit 1; }
for t in head base; do
  cd $D/$t
  for cell in seed mkdir k106 k109 r6; do
    S=$SL/k497-cells/$t-$cell; T=/tmp/efs/runs/k497-cells/$t-$cell; M=/tmp/efs/mounts/k497-cells
    mkdir -p $S $T $M
    case $cell in
      seed|mkdir) c="python3 -u $D/head/scripts/evidence/k497/${cell}_cell.py";;
      k106) c="env K106_QUOTA=16G K106_KEEP=1 python3 -u tests/test_k106_halt_fsync_live.py";;
      k109) c="python3 -u tests/test_k109_stalled_member_unmount.py";;
      r6) c="python3 -u tests/test_r6_k383_mounted_restart.py --members 4";;
    esac
    EFS_STORE_ROOT=$S EFS_MOUNT_ROOT=$M TMPDIR=$T EFS_EVIDENCE_PORTS=19760-19799 timeout 900 $c > $D/$t-$cell.cell 2>&1
    echo "$t $cell rc=$? logs=$(find $T -name "*.log" | wc -l)"
    grep -rhaoE "degraded acknowledgement, fragment [0-9] for node [0-9]+|degraded acknowledgement could not be recorded|degraded acknowledgements in the" $S $T $D/$t-$cell.cell 2>/dev/null | sort | uniq -c
  done
done
echo CELLS-DONE
