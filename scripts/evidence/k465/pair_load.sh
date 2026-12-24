#!/bin/bash
# 12 mounts x 8 writers, alternating head/base on one RDMA host alone, with each run's metadata calls and waits.
# usage: pair_load.sh HEAD BASE PAIRS   (commits present in ~/orcd/scratch/efs/efs-src.git; run on node9900, node9901 or fstor007, alone)
# PAIR_TRANSPORT=tcp: calls and waits only, not the RDMA open() p99 comparison.
# Each run prints TRANSPORT from the first lines of its members and mounts; TRANSPORT-BAD: one did not say RDMA.
H=$1 B=$2 N=$3
P=$HOME/orcd/scratch/efs; RUN=${PAIR_RUN:-$(date +%m%d-%H%M%S)} # a run directory is never used twice: the harness refuses it, and old results would be read again
R=$P/pairload; S=/data1/efs/runs/pairload/$RUN; M=/data1/efs/mounts/pairload/$RUN
export EFS_TRANSPORT=${PAIR_TRANSPORT:-rdma} EFS_RDMA_DEV=mlx5_0 EFS_RPC_PROF=1
mountpoint -q /data1 || { echo no /data1; exit 1; }
mkdir -p $R/out/$RUN $S $M && cd $R && : > out/$RUN/results.tsv || exit 1
for t in t-$H t-$B; do
  [ -d $t ] || { mkdir $t && git -C $P/efs-src.git archive ${t#t-} | tar -x -C $t; } || exit 1
done
mkdir -p t-$H/scripts/evidence/k465
for f in wrap_driver.py summ.py build_arm.sh; do sed 's/k465load/pairload/g' t-$H/scripts/evidence/k465/$f > $f; done
# the client prints its RPC-PROF line at most every 2 s, which loses nearly all of a short run: in both trees, print on every call
for t in t-$H t-$B; do
  sed -i 's/now - last < 2000000ull)/now - last < 1ull)/' $t/src/client/inode_rpc.c && grep -q 'now - last < 1ull)' $t/src/client/inode_rpc.c || { echo PROF-PATCH-FAILED; exit 3; }
done
for t in t-$H t-$B; do cp t-$H/scripts/evidence/k465/k387_cap_cell.py $t/tests/; bash build_arm.sh $t || { echo BUILD-FAILED; exit 3; }; done
echo "run=$RUN transport=$EFS_TRANSPORT head=$H base=$B pairs=$N"
run_one() { # tree label pair
  local name=$2-$3
  echo "before $name load=$(cut -d' ' -f1-3 /proc/loadavg) busy=$(ps -eo pcpu=,user=,comm= --sort=-pcpu | awk '$1>50' | head -4 | tr -s ' \n' ' ')"
  mkdir -p $S/$name/tmp $M/$name $R/out/$RUN/$name || return 1
  (cd $R/$1 && EFS_STORE_ROOT=$S/$name EFS_MOUNT_ROOT=$M/$name TMPDIR=$S/$name/tmp K387_MOUNTS=12 K387_WRITERS=8 /usr/bin/python3 $R/wrap_driver.py $2 $3 $R/out/$RUN/$name > $R/out/$RUN/$name/driver.log 2>&1); local rc=$?
  /usr/bin/python3 $R/summ.py $R/out/$RUN/$name $1 $2 $3 $rc >> out/$RUN/results.tsv
  echo "done $name rc=$rc load=$(cut -d' ' -f1 /proc/loadavg)"
  local logs=($S/$name/*/*.log) want="transport rdma: rdma on $EFS_RDMA_DEV" ok other
  ok=$(grep -lE "(efsd|efs-fuse): $want" "${logs[@]}" 2>/dev/null | wc -l); other=$(grep -hE '(efsd|efs-fuse): transport ' "${logs[@]}" 2>/dev/null | grep -vc "$want")
  echo "TRANSPORT $name logs=${#logs[@]} rdma=$ok other=$other"
  [ $ok -eq ${#logs[@]} ] && [ $other -eq 0 ] || echo "TRANSPORT-BAD $name"
  tail -1 out/$RUN/results.tsv | tr '\t' ' ' | grep -o 'wall_s=.*' | cut -c1-600
  echo "counts $name $(/usr/bin/python3 $R/t-$H/scripts/evidence/k465/rpc_counts.py $S/$name)"
}
for p in $(seq $N); do
  if [ $((p % 2)) -eq 1 ]; then run_one t-$H head $p; run_one t-$B base $p; else run_one t-$B base $p; run_one t-$H head $p; fi
done
echo DONE
