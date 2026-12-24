#!/bin/bash
O=/Users/mike/git/efs/.claude/coord-scripts/orcd
D=/private/tmp/claude-501/s/193927003009/scratchpad/k531/own
P=172.16.223.63:19741; N=172.16.223.63:19751
prn_stuck=0; plain_stuck=0
for k in $(seq 12); do
  for arm in plain prn; do
    seed=$P; [ $arm = prn ] && seed=$N
    $O fcstor005 "bash \$HOME/orcd/scratch/efs/k531-own/round-own.sh $arm $k $seed" > $D/$arm-r$k.txt 2>&1
    r=$(grep ROUND_RESULT $D/$arm-r$k.txt | tail -1); echo "${r:-$arm round $k: no ROUND_RESULT}"
    if [ $arm = plain ] && [[ "$r" == *"stuck=1"* ]] && [ ! -e $D/PLAIN_FIRST_STUCK ]; then echo "$r" > $D/PLAIN_FIRST_STUCK; fi
    if [ $arm = prn ] && [[ "$r" == *"stuck=1"* ]]; then prn_stuck=$((prn_stuck+1)); fi
  done
  [ $prn_stuck -ge 3 ] && break
done
echo "DRIVER_DONE prn_stuck=$prn_stuck"
