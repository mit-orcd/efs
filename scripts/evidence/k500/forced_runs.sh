# forced_runs.sh: the forced two-mount arm and the own chain, 512497048c74 (base) and 00adeecf7 (head), two runs each.
# R/in holds d.gz (git diff 512497048c74 00adeecf7, gzip), forced.py and forced_print.py; O/head0 is a clean tree of 512497048c74.
R=$HOME/orcd/scratch/efs/00adeecf7-k500g; O=$HOME/orcd/scratch/efs/k474g-512497048; L=$R/logs/forced
die() { echo "$*"; echo ALLDONE; exit 1; }
grep -q " /data1 " /proc/mounts || die "no /data1 volume"
S=/data1/efs/runs/k500g-fc; M=/data1/efs/mounts/k500g-fc; mkdir -p $S $M $L || die mkdir
for t in base head; do
  [ -e $R/fc-$t ] && die "$R/fc-$t exists"; cp -a $O/head0 $R/fc-$t || die cp
  [ $t = head ] && { (cd $R/fc-$t && gzip -dc $R/in/d.gz | git apply --whitespace=nowarn) || die "diff failed"; }
  mkdir -p $R/fc-$t/scripts/evidence/k500
  cp $R/in/forced.py $R/fc-$t/scripts/evidence/k500/
  python3 $R/in/forced_print.py $R/fc-$t || die "print patch $t"
  (cd $R/fc-$t && make -j48 EFS_FAULTS=1 all tests/faults/efsd > $L/build-$t.log 2>&1) || die "build failed $t"
  echo "$(date +%F_%T) host=$(hostname -s) built $t cc=$(gcc -dumpfullversion)"
done
for arm in forced chain; do for i in 1 2; do for t in base head; do
  a=; [ $arm = chain ] && a=chain
  (cd $R/fc-$t && EFS_STORE_ROOT=$S TMPDIR=$M timeout 600 python3 scripts/evidence/k500/forced.py $a > $L/$arm-$t-$i.log 2>&1); echo "== $arm $t round=$i rc=$?"
  grep -a "CHAIN\|FORCED\|record ci\|report sent\|report-stale\|NOTRUN\|Error\|present\|zero\|fsync\|kept store\|^[0-9:]* " $L/$arm-$t-$i.log | grep -v record_base=ffffffff | sed "s/.*Z k500 record ci=0 /  /; s/report-stale.*/ -> report-stale/" | cut -c1-200
done; done; done
echo ALLDONE
