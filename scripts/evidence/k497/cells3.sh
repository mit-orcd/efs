# r6 (one member restarted and killed) twice more per tree; then the branch head built and the K497 units. usage: cells3.sh SLOT
D=$HOME/orcd/scratch/efs/67b4ba694-k497; SL=/data1/$1
findmnt $SL >/dev/null && test -w $SL || { echo "no writable $SL"; exit 1; }
for n in 2 3; do for t in head base; do
  cd $D/$t; S=$SL/k497-cells/$t-r6-run$n; T=/tmp/efs/runs/k497-cells/$t-r6-run$n; M=/tmp/efs/mounts/k497-cells; mkdir -p $S $T $M
  EFS_STORE_ROOT=$S EFS_MOUNT_ROOT=$M TMPDIR=$T EFS_EVIDENCE_PORTS=19760-19799 timeout 900 python3 -u tests/test_r6_k383_mounted_restart.py --members 4 > $D/$t-r6-run$n.cell 2>&1
  echo "$t r6 run $n rc=$? node3 marks=$(grep -rhE "degraded mark ino.*node=3" $S | wc -l) node4 marks=$(grep -rhE "(degraded|recovery)-?.?mark ino.*node=4" $S | wc -l) audit node3 checked=$(grep -rhE "audit node 3 .*complete" $S | grep -oE "checked=[0-9]+" | tr "\n" " ")"
  grep -rh "degraded acknowledgements at unmount" $S | sed -E 's/^[^ ]+ //' | sort | uniq -c
done; done
echo CELLS-DONE
rm -rf $D/head2; cp -a $D/head $D/head2 || exit 1; cd $D/head2 && tar xf $D/head-src.tar && make -j24 > $D/head2-build.out 2>&1; echo "head2 build rc=$?"
for u in test_k497_report_unformed test_k497_second_copy test_create_retry_identity; do python3 tests/$u.py > $D/head2-$u.out 2>&1; echo "$u rc=$?"; done
echo ALL-DONE
