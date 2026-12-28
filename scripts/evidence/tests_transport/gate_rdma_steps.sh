#!/bin/bash
# usage (held fcstor mount host with an mlx5 card, in a screen): gate_rdma_steps.sh RUN /data1/NN TREE_REF COMMIT12
# The three live gate steps over TCP and RDMA through qualify.py on one RDMA cell, then each script forced back to TCP
# under EFS_TRANSPORT=rdma, which must fail. Logs under /tmp/efs/logs/RUN, gate results under /data1/NN/RUN/o.
R=${1:?run}; V=${2:?store volume}; REF=${3:?tree ref}; C=${4:?commit}
S=/tmp/efs/runs/$R/src; D=$V/$R; O=/tmp/efs/logs/$R; M=/tmp/efs/mounts/$R; DEV=${DEV:-mlx5_2}
mkdir -p $S $D/tmp $O $M
exec > $O/run.log 2>&1
git -C ~/orcd/scratch/efs/efs-src.git archive $REF | tar -x -C $S || exit 1
cd $S && make libfuse > $O/make.log 2>&1 && EFS_GIT_ID=$C EFS_GIT_DESCRIBE=$C EFS_GIT_BRANCH=gate make -j8 efsd efs-fuse efs-mgmt \
    libefs.a tests/faults/efsd >> $O/make.log 2>&1 || { echo BUILD FAILED; exit 1; }
export TMPDIR=$D/tmp EFS_STORE_ROOT=$D EFS_MOUNT_ROOT=$M
for t in test_candidate_run test_qualify_driver test_namespace_fixture test_fixture_interrupt; do
  env -u EFS_TRANSPORT timeout 900 python3 tests/$t.py </dev/null > $O/py-$t.log 2>&1; echo "UNIT $t rc=$?"; done
timeout -k 60 3600 python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-3 --candidate $C \
    --work $D/w --out $D/o --rdma-dev $DEV --port-base 24140 --private-port-base 24300 --gates \
    identity,topology,k13-tickets,k13-tickets-rdma,fragment-integrity,fragment-integrity-rdma,d5-expiry,d5-expiry-rdma \
    </dev/null > $O/qualify.out 2>&1
echo "QUALIFY rc=$?"
sed "s/EFS_TRANSPORT=run_transport(os.environ),/EFS_TRANSPORT='tcp',/" tests/live/k13_ticket_cluster.py > tests/live/break_k13.py
sed "s/transport=run_transport(os.environ))/transport='tcp')/" tests/live/fragment_integrity.py > tests/live/break_fragment.py
sed "s/transport = 'rdma' if .* else 'tcp'$/transport = 'tcp'/" tests/posix/posix_expiry.py > tests/posix/break_expiry.py
for f in live/break_k13 live/break_fragment posix/break_expiry; do echo "forced lines in $f: $(grep -cE "EFS_TRANSPORT='tcp'|transport='tcp'\)|transport = 'tcp'$" tests/$f.py)"; done
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=$DEV
timeout -k 30 900 python3 tests/live/break_k13.py --source $S --work $D/bk/run --port 24420 </dev/null > $O/break-k13.log 2>&1; echo "BREAK k13 rc=$?"
timeout -k 30 900 python3 tests/live/break_fragment.py </dev/null > $O/break-fragment.log 2>&1; echo "BREAK fragment rc=$?"
mkdir -p $D/bx1 $D/bx2 $M/bx/mnt $M/bx/peer
timeout -k 30 1800 python3 tests/posix/break_expiry.py $M/bx/mnt --suite expiry --root $D/bx1 --root $D/bx2 --peer-mount $M/bx/peer \
    --port 24440 --no-posix </dev/null > $O/break-expiry.log 2>&1; echo "BREAK expiry rc=$?"
echo DONE
