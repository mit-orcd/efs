R=$HOME/orcd/scratch/efs/k387land; . $R/env.sh; exec </dev/null
for i in 1 2 3; do for a in head base; do arm $a; EFS_SAN_ONLY=k36_recovery timeout 900 bash tests/sanitizer_check.sh tsan > $R/k36-$a-$i.log 2>&1; rc=$?; echo "$a $i rc=$rc $(grep VERDICT $R/k36-$a-$i.log | cut -d';' -f1) $(grep -o "node 3 did not refuse one" $R/k36-$a-$i.log | head -1)"; done; done
echo DONE
