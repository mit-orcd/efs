set -u
G=$HOME/orcd/scratch/efs/efs-src.git
for p in base:cfae126f8713 fix:106d3ad3ead1; do
  n=${p%:*}; c=${p#*:}; T=$HOME/orcd/scratch/efs/k473g-1223/kc-$n; [ ! -e $T ] || { echo exists $T; continue; }; mkdir $T
  git -C $G archive $c | tar -x -C $T
  (cd $T && { [ $n = base ] || python3 $HOME/orcd/scratch/efs/k473g-1223/reach.py; } && make -j12 FUSE_ROOTS=$HOME/efs/libfuse all efsd > build.log 2>&1) && echo BUILD ok $n || { echo BUILD FAIL $n; grep -m5 -E "error|FAIL" $T/build.log; }
done
T=$HOME/orcd/scratch/efs/k473g-1223/kc-fix
gcc -O2 -pthread -o $HOME/orcd/scratch/efs/k473g-1223/load-pause $T/scripts/evidence/k473/k473_load.c && echo LOAD ok
echo BUILD-END
