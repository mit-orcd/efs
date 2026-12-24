# pairs.sh STORE_BASE MOUNT_BASE: ten alternating pairs of cell.py, head 512497048c74 and base 406d747d0d09, both with
# count.py's counters. Copies the gate's head0/base0 trees beside this script's run directory.
R=$HOME/orcd/scratch/efs/k474g-512497048; G=$HOME/k474-up/g; L=$R/logs/k500
mkdir -p $1/k500 $2-k500 $L || { echo ALLDONE; exit 1; }
for t in head base; do
  [ -d $R/$t-k500 ] && { echo "$t-k500 exists"; } || cp -a $R/${t}0 $R/$t-k500
  d=$R/$t-k500/scripts/evidence/k500; mkdir -p $d; cp $G/cell.py $d/
  grep -q g_k500_window $R/$t-k500/src/client/write.c || python3 $G/count.py $R/$t-k500 || { echo ALLDONE; exit 1; }
  (cd $R/$t-k500 && make -j48 all tests/faults/efsd > $L/build-$t.log 2>&1) || { echo "build failed $t"; echo ALLDONE; exit 1; }
  echo "$(date +%F_%T) host=$(hostname -s) built $t commit=$(cat $R/$t-k500/.commit) cc=$(gcc -dumpfullversion) 'make -j48 all tests/faults/efsd' + count.py"
done
for i in $(seq 1 ${PAIRS:-10}); do for t in $([ $((i%2)) = 1 ] && echo base head || echo head base); do
  l0=$(cut -d' ' -f1 /proc/loadavg); s0=$SECONDS
  (cd $R/$t-k500 && EFS_STORE_ROOT=$1/k500 TMPDIR=$2-k500 timeout 900 python3 scripts/evidence/k500/cell.py > $L/$t-$i.log 2>&1); rc=$?
  echo "k500 pair=$i $t rc=$rc $(grep -a '^K500RUN' $L/$t-$i.log | cut -c9-) s=$((SECONDS-s0)) load=$l0"
done; done
echo ALLDONE
