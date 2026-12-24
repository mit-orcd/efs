R=$HOME/orcd/scratch/efs/k387land; . $R/env.sh; exec </dev/null
while ! grep -q '^DONE' $R/k36b.out; do sleep 20; done
arm head
for i in $(seq 1 10); do EFS_SAN_ONLY=k106_accept_starved timeout 900 bash tests/sanitizer_check.sh tsan > $R/k106-$i.log 2>&1; echo "head $i rc=$? $(grep VERDICT $R/k106-$i.log | cut -d';' -f1)"; done
echo DONE
