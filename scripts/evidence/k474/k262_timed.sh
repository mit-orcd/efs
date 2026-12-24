# k262_timed.sh STORE_BASE MOUNT_BASE: 30 timed K262 runs a tree, alternating, every read logged (k262_count.py).
# Needs k262_timed_publication.c, run_timed.py, analyse_timed.py (e7ef7dbe4, claude/live-gate) beside this script and
# the k262 lane's built trees. Waits for that lane to end first.
R=$HOME/orcd/scratch/efs/k474g-512497048; G=$HOME/k474-up/g; L=$R/logs/k262t
until grep -q ALLDONE $G/k262.log; do sleep 30; done
export EFS_EVIDENCE_PORTS=35500-35999
mkdir -p $1/k262t $2-k262t $L || { echo ALLDONE; exit 1; }
for t in head base; do d=$R/$t-k262/scripts/evidence/k262; mkdir -p $d; cp $G/run_timed.py $G/analyse_timed.py $d/
  sed -f $G/k262_every_read.sed $G/k262_timed_publication.c > $d/k262_timed_publication.c
  [ $(grep -c '"X %' $d/k262_timed_publication.c) = 1 ] || { echo "$t patch failed"; echo ALLDONE; exit 1; }; done
for i in $(seq 1 30); do for t in $([ $((i%2)) = 1 ] && echo base head || echo head base); do
  l0=$(cut -d' ' -f1 /proc/loadavg)
  (cd $R/$t-k262 && EFS_STORE_ROOT=$1/k262t TMPDIR=$2-k262t timeout 600 python3 scripts/evidence/k262/run_timed.py > $L/$t-$i.log 2>&1); rc=$?
  w=$(sed -n 's/^work directory //p' $L/$t-$i.log)
  echo "k262t run=$i $t rc=$rc $([ -n "$w" ] && python3 $G/k262_count.py $w) $(grep -a '^torn reads' $L/$t-$i.log | tail -1) load=$l0"
done; done
echo ALLDONE
