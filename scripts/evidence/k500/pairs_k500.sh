# pairs_k500.sh STORE MOUNT_BASE: ten alternating pairs of cell.py, the fix (head) and 512497048c74 (base), with
# count_body.py's counters. R holds the two clean trees base/ and head/; run from anywhere.
R=${R:?set R to the directory holding base/ and head/}; L=$R/logs/pairs
mkdir -p $1 $2 $L || { echo ALLDONE; exit 1; }
for t in head base; do
  [ -d $R/$t-pairs ] || cp -a $R/$t $R/$t-pairs
  (cd $R/$t-pairs && make -s clean > /dev/null 2>&1; python3 $R/head/scripts/evidence/k500/count_body.py $R/$t-pairs &&
   mkdir -p scripts/evidence/k500 && cp -u $R/head/scripts/evidence/k500/cell.py scripts/evidence/k500/ &&
   make -j48 all tests/faults/efsd > $L/build-$t.log 2>&1) || { echo "build failed $t"; echo ALLDONE; exit 1; }
  echo "$(date +%F_%T) host=$(hostname -s) built $t commit=$(cat $R/$t-pairs/.commit) cc=$(gcc -dumpfullversion)"
done
for i in $(seq 1 ${PAIRS:-10}); do for t in $([ $((i%2)) = 1 ] && echo base head || echo head base); do
  l0=$(cut -d' ' -f1 /proc/loadavg); s0=$SECONDS; : > $L/mark
  (cd $R/$t-pairs && EFS_STORE_ROOT=$1 TMPDIR=$2 timeout 900 python3 scripts/evidence/k500/cell.py > $L/$t-$i.log 2>&1); rc=$?
  body=$(find $2 -maxdepth 4 -type f -newer $L/mark -name '*.log' -exec grep -a -h 'efs: k500body' {} + | sed 's/.*k500body //' | tr '\n' ';')
  echo "k500 pair=$i $t rc=$rc $(grep -a '^K500RUN' $L/$t-$i.log | cut -c9-) body[$body] s=$((SECONDS-s0)) load=$l0"
done; done
echo ALLDONE
