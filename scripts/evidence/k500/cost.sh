# cost.sh STORE_BASE MOUNT_BASE: cost.py on 512497048c74 ("head") and on it plus k500-a.diff ("a": the fix), three alternating
# rounds each at 1 and 4 threads. Trees are copies of the gate's head0.
R=$HOME/orcd/scratch/efs/k474g-512497048; G=$HOME/k474-up/g; S=${SUF:-cost}; L=$R/logs/k500$S
mkdir -p $1/k500cost $2-k500cost $L || { echo ALLDONE; exit 1; }
for t in head a; do
  [ -d $R/$t-$S ] && { echo "$t-$S exists"; echo ALLDONE; exit 1; }
  cp -a $R/head0 $R/$t-$S; d=$R/$t-$S/scripts/evidence/k500; mkdir -p $d; cp $G/cost.py $d/
  [ $t = head ] || (cd $R/$t-$S && git apply --whitespace=nowarn $G/k500-a.diff) || { echo "diff failed"; echo ALLDONE; exit 1; }
  python3 $G/cost_count.py $R/$t-$S || { echo ALLDONE; exit 1; }
  (cd $R/$t-$S && make -j48 all tests/faults/efsd > $L/build-$t.log 2>&1) || { echo "build failed $t"; echo ALLDONE; exit 1; }
  echo "$(date +%F_%T) host=$(hostname -s) built $t cc=$(gcc -dumpfullversion)"
done
for n in 1 4; do for i in 1 2 3; do for t in head a; do
  (cd $R/$t-$S && EFS_STORE_ROOT=$1/k500cost TMPDIR=$2-k500cost timeout 900 python3 scripts/evidence/k500/cost.py $n > $L/$t-$n-$i.log 2>&1); rc=$?
  echo "cost $t round=$i rc=$rc $(grep -a '^COST' $L/$t-$n-$i.log | cut -c6-)"
done; done; done
echo ALLDONE
