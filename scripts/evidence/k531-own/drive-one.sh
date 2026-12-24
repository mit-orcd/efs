#!/bin/bash
O=/Users/mike/git/efs/.claude/coord-scripts/orcd
D=/private/tmp/claude-501/s/193927003009/scratchpad/k531/own2
PLAIN=172.16.223.63:19741; ONE=172.16.223.63:19761
one_stuck=0
for i in $(seq 12); do
  k=$((12 + i))
  $O fcstor005 "bash \$HOME/orcd/scratch/efs/k531-own/round-own.sh plain $k $PLAIN" > $D/plain-r$k.txt 2>&1
  r=$(grep ROUND_RESULT $D/plain-r$k.txt | tail -1); echo "${r:-plain round $k: no result}"
  $O fcstor005 "bash \$HOME/orcd/scratch/efs/k531-own/round-own.sh one $i $ONE" > $D/one-r$i.txt 2>&1
  r=$(grep ROUND_RESULT $D/one-r$i.txt | tail -1); echo "${r:-one round $i: no result}"
  if [[ "$r" == *"stuck=1"* ]]; then one_stuck=$((one_stuck+1)); echo "ONE_STUCK_COUNT $one_stuck"; fi
  [ $one_stuck -ge 2 ] && break
done
echo "DRIVER_DONE one_stuck=$one_stuck"
