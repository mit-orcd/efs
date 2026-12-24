R=$HOME/orcd/scratch/efs/k387land; . $R/env.sh; exec </dev/null
for a in head:7bc9137aae trial:25ae5e1746; do IFS=: read n c <<< "$a"; T=$HOME/orcd/scratch/efs/$c-k387rt3; mkdir $T || exit 9
  git -C $HOME/orcd/scratch/efs/efs-src.git archive $c | tar -x -C $T; bash $R/rtpatch.sh $T >/dev/null
  (cd $T && grep -q 'MAX_CONNS 128' src/server/server_internal.h && grep -q K395D src/client/node_cache.c && make -j64 all tests/faults/efsd > $R/build-rt3-$n.log 2>&1) || { echo BUILD FAIL $n; echo DONE; exit 1; }; echo built $n; done
for run in head:1 trial:1 trial:2 head:2 head:3 trial:3; do IFS=: read a n <<< "$run"
  case $a in head) T=$HOME/orcd/scratch/efs/7bc9137aae-k387rt3;; trial) T=$HOME/orcd/scratch/efs/25ae5e1746-k387rt3;; esac
  export TMPDIR=$D/rt3/$a-$n EFS_STORE_ROOT=$D/rt3/$a-$n; mkdir -p $TMPDIR; cd $T || exit 9
  t=$(date +%s); K387_MOUNTS=12 timeout 900 python3 scripts/evidence/k387/limit_restart_cell.py $a $n $TMPDIR/out > $TMPDIR/out.log 2>&1
  echo "== $a round $n rc=$? secs=$(($(date +%s)-t)) load=$(cut -d' ' -f1 /proc/loadavg)"; python3 $R/rt2rt.py $TMPDIR/out
done
echo DONE
