# usage: bash rt3arm.sh  (on a host held alone). The 12-mount restart cell, three arms alternating, three rounds each;
# every arm runs head's copy of the cell. Two-copy figure (rt2rt.py) and K502's mounted figure (the RL CELL line).
R=$HOME/orcd/scratch/efs/k387land; . $R/env.sh; exec </dev/null
G=$HOME/orcd/scratch/efs/efs-src.git; HEAD_SHA=$1
declare -A SHA=([head]=$HEAD_SHA [base]=c3bfd47ee0 [trial]=25ae5e1746) T
for a in head base trial; do T[$a]=$HOME/orcd/scratch/efs/${SHA[$a]}-k387fin3; mkdir ${T[$a]} || exit 9
  git -C $G archive ${SHA[$a]} | tar -x -C ${T[$a]}; bash $R/rtpatch.sh ${T[$a]} >/dev/null
  git -C $G show $HEAD_SHA:scripts/evidence/k387/limit_restart_cell.py > ${T[$a]}/scripts/evidence/k387/limit_restart_cell.py 2>/dev/null ||
    { mkdir -p ${T[$a]}/scripts/evidence/k387; git -C $G show $HEAD_SHA:scripts/evidence/k387/limit_restart_cell.py > ${T[$a]}/scripts/evidence/k387/limit_restart_cell.py; }
  (cd ${T[$a]} && grep -q 'MAX_CONNS 128' src/server/server_internal.h && make -j64 all tests/faults/efsd > $R/build-fin3-$a.log 2>&1) || { echo BUILD FAIL $a; echo DONE; exit 1; }; echo built $a ${SHA[$a]}; done
for run in head:1 base:1 trial:1 base:2 trial:2 head:2 trial:3 head:3 base:3; do IFS=: read a n <<< "$run"
  export TMPDIR=$D/fin3/$a-$n EFS_STORE_ROOT=$D/fin3/$a-$n; mkdir -p $TMPDIR; cd ${T[$a]} || exit 9
  t=$(date +%s); K387_MOUNTS=12 timeout 900 python3 scripts/evidence/k387/limit_restart_cell.py $a $n $TMPDIR/out > $TMPDIR/out.log 2>&1
  echo "== $a round $n rc=$? secs=$(($(date +%s)-t)) load=$(cut -d' ' -f1 /proc/loadavg)"; python3 $R/rt2rt.py $TMPDIR/out; grep '^RL CELL' $TMPDIR/out.log
done
echo DONE
