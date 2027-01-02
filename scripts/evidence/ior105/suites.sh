#!/bin/bash
ID=${1:?tracker session id}; O=${EFS_COORD:-/Users/mike/git/efs/.claude/coord-scripts}; cd "$(dirname "$0")"
h_() { h=$1; shift; /usr/bin/perl -e 'alarm shift; exec @ARGV' 60 $O/orcd $h "$@"; }
h_ fcstor007 'cat > ~/efs/ior105/check.py' < check.py || exit 1
for n in 1 2 3 4; do
  RUN=ior105-c0$n-0102
  for h in fcstor007 fcstor008 fcstor005; do EFS_REUSE_HOLD=1 $O/checkout.sh $ID ior-confirm-105 "$RUN" $h performance >/dev/null || exit 1; done
  $O/checkout.sh $ID ior-confirm-105 "$RUN" fcstor003 cluster >/dev/null || exit 1
  echo "$(date -u +%T) start $RUN"
  for h in fcstor007 fcstor008 fcstor005; do
    h_ $h "cd ~/orcd/scratch/efs/$RUN/$h && screen -dmS $RUN-$h bash -c 'python3 -Bu \"../\$1.py\" >run.out 2>run.err; echo \$? >run.exit' bash server" </dev/null || exit 1
  done
  ready=
  for i in $(seq 1 20); do
    sleep 10
    h_ fcstor003 "cd ~/orcd/scratch/efs/$RUN && grep -qx ready fcstor007.steps && grep -qx ready fcstor008.steps && grep -qx ready fcstor005.steps" </dev/null && { ready=1; break; }
  done
  [ -n "$ready" ] || { echo "servers not ready $RUN"; exit 1; }
  h_ fcstor003 "cd ~/orcd/scratch/efs/$RUN/fcstor003 && screen -dmS $RUN-fcstor003 bash -c 'python3 -Bu \"../\$1.py\" >run.out 2>run.err; echo \$? >run.exit' bash driver" </dev/null || exit 1
  over=
  for i in $(seq 1 90); do
    sleep 60
    c=$(h_ fcstor003 "cd ~/orcd/scratch/efs/$RUN && ls */run.exit 2>/dev/null | wc -l; tail -qn1 fcstor003.steps" </dev/null) || continue
    echo "$(date -u +%T) $RUN $(echo $c)"
    [ "$(echo "$c" | head -1 | tr -d ' ')" = 4 ] && { over=1; break; }
  done
  [ -n "$over" ] || { echo "$RUN did not finish"; exit 1; }
  r=$(h_ fcstor003 "python3 -B ~/efs/ior105/check.py $RUN" </dev/null); echo "$r"
  [ "$(echo "$r" | tail -1)" = VALID ] || { echo "STOP $RUN"; exit 1; }
done
echo ALL-VALID
