#!/bin/bash
# usage (held fcstor mount host with an mlx5 card, in a screen): gate_rdma_shapes.sh RUN /data1/NN TREE_REF COMMIT12
# Three tests, fragment-integrity's TCP step and its NOTRUN, then k13-tickets-rdma and d5-expiry-rdma on RDMA cells of
# 4, 5, 6 and 9 members (loopback). Logs under /tmp/efs/logs/RUN, gate results under /data1/NN/RUN/nN/o.
R=${1:?run}; V=${2:?store volume}; REF=${3:?tree ref}; C=${4:?commit}
S=/tmp/efs/runs/$R/src; D=$V/$R; O=/tmp/efs/logs/$R; M=/tmp/efs/mounts/$R; DEV=${DEV:-mlx5_2}
mkdir -p $S $D/tmp $O $M
exec > $O/run.log 2>&1
git -C ~/orcd/scratch/efs/efs-src.git archive $REF | tar -x -C $S || exit 1
cd $S && make libfuse > $O/make.log 2>&1 && EFS_GIT_ID=$C EFS_GIT_DESCRIBE=$C EFS_GIT_BRANCH=gate make -j8 efsd efs-fuse efs-mgmt \
    libefs.a tests/faults/efsd >> $O/make.log 2>&1 || { echo BUILD FAILED; exit 1; }
export TMPDIR=$D/tmp EFS_STORE_ROOT=$D EFS_MOUNT_ROOT=$M
for t in test_qualify_driver test_candidate_run test_fixture_interrupt; do
  env -u EFS_TRANSPORT timeout 900 python3 tests/$t.py </dev/null > $O/py-$t.log 2>&1; echo "UNIT $t rc=$?"; done
EFS_TRANSPORT=rdma timeout 300 python3 tests/live/fragment_integrity.py </dev/null > $O/fragment-rdma.log 2>&1
echo "NOTRUN-CHECK fragment rc=$? $(tail -1 $O/fragment-rdma.log)"
# --skip replaces the matrix's skip list, which drops k13 and d5 steps at 6 and 9 members
for n in 4 5 6 9; do
  gates=identity,topology,k13-tickets-rdma,d5-expiry-rdma; [ $n = 4 ] && gates=$gates,fragment-integrity
  timeout -k 60 3600 python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-$n --candidate $C \
      --work $D/n$n/w --out $D/n$n/o --skip soak --rdma-dev $DEV --port-base 24140 --private-port-base 24300 --gates $gates \
      </dev/null > $O/qualify-$n.out 2>&1
  echo "QUALIFY members=$n rc=$?"
done
echo DONE
