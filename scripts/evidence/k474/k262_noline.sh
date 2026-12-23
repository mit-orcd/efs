# k262_noline.sh STORE_BASE MOUNT_BASE: one pair of the timed run without the every-read log line, for its effect on the
# read count. Waits for k262_timed.sh, then puts the unpatched program back into the same trees.
R=$HOME/orcd/scratch/efs/k474g-512497048; G=$HOME/k474-up/g; L=$R/logs/k262t
until grep -q ALLDONE $G/k262t.log; do sleep 30; done
export EFS_EVIDENCE_PORTS=35500-35999
for t in base head; do
  cp $G/k262_timed_publication.c $R/$t-k262/scripts/evidence/k262/
  (cd $R/$t-k262 && EFS_STORE_ROOT=$1/k262t TMPDIR=$2-k262t timeout 600 python3 scripts/evidence/k262/run_timed.py > $L/$t-noline.log 2>&1); rc=$?
  w=$(sed -n 's/^work directory //p' $L/$t-noline.log)
  echo "noline $t rc=$rc $([ -n "$w" ] && cat $w/reader-*.out | awk '$1=="N"{r+=$2; t+=$3} END{print "reads=" r " torn=" t}') load=$(cut -d' ' -f1 /proc/loadavg)"
done
echo ALLDONE
