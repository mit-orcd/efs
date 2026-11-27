#!/bin/bash
# K170 timed pairs on node9900: five alternating 32-task pairs, devel (/tmp/efs-k170-d) vs fixed (/tmp/efs-k170-f).
unset EFS_FUSE_PREFIX; export TMPDIR=/tmp/efs-k170-tmp
OUT=$HOME/efs-artifacts/k170-20261124/pairs; mkdir -p $OUT
F=/tmp/efs-k170-f; D=/tmp/efs-k170-d; i=0
for pair in "devel fixed" "fixed devel" "devel fixed" "fixed devel" "devel fixed"; do
 for v in $pair; do
  i=$((i+1)); [ $v = fixed ] && T=$F || T=$D
  for w in $(seq 1 60); do l=$(cut -d' ' -f1 /proc/loadavg); awk -v l=$l 'BEGIN{exit !(l<2)}' && break; sleep 10; done
  { date; cat /proc/loadavg; export SCREENDIR=$HOME/.screen; screen -ls; pgrep -u $USER -af 'efsd|efs-fuse|ior|sanitizer_check|make_test|qualify' | grep -v -e pgrep -e efs-k170 | cut -c1-120; } > $OUT/before-$i-$v
  awk -v l=$(cut -d' ' -f1 /proc/loadavg) 'BEGIN{exit !(l>=2)}' && { echo "load not quiet" > $OUT/abort-$i; echo 1 > $OUT/done; exit 1; }
  python3 $F/scripts/evidence/ior/ior_scaling.py run --tree $T --ior $HOME/efs-tools/ior-4.0.0/bin/ior --mpiexec $HOME/anaconda3/bin/mpiexec --out $OUT/ior-$i-$v --work /tmp/efs-k170-work --tag $v$i --members 3 --runs 1 --np 32 --easy-t 2m --easy-b 512m --hard-s 10 --port-base 19300 > $OUT/ior-$i-$v.log 2>&1
  echo $? > $OUT/done.$i
 done
done
echo 0 > $OUT/done
