#!/bin/bash
# p1x.sh S [--small]: on fstor007, the make test-all commands node9900 left NOTRUN for its host (copy of level2-104/p1x.sh
# with the 1.0.5.0 items). Each once. --small: the build and one unit. Removes nothing. rc is not the verdict: read the log.
set -u
S=${1:?usage: p1x.sh COMMIT [--small]} C=${1:0:12} SMALL=${2:-}
R=/data1/efs/runs/l2a-p1x${SMALL:+-small} M=/data1/efs/mounts/l2a-p1x${SMALL:+-small}
[ ! -e $R/tree ] || { echo "NOTRUN $R/tree exists"; exit 2; }
mkdir -p $R/tree $R/faults $R/stores $R/tmp $M || exit 2
git -C ~/orcd/scratch/efs/efs-src.git archive src/$C-tree | tar -x -C $R/tree || exit 2
git -C ~/orcd/scratch/efs/efs-src.git archive src/$C-tree | tar -x -C $R/faults || exit 2
export EFS_GIT_ID=$C EFS_GIT_DESCRIBE=$C EFS_GIT_BRANCH=level2-105 EFS_SOURCE_ID=$S PYTHONDONTWRITEBYTECODE=1
export EFS_STORE_ROOT=$R/stores TMPDIR=$R/tmp EFS_MOUNT_ROOT=$M
H=$(hostname -s)
run() { # name dir cmd
    echo "$(date +%s) start $1 $H" >>$R/times.txt
    rc=0; (cd $2 && timeout 1500 bash -c "$3") </dev/null >$R/$1.log 2>&1 || rc=$?
    echo "$(date +%s) end $1 $H" >>$R/times.txt; echo "$1 $rc" | tee -a $R/rc.txt; }
export EFS_TRANSPORT=tcp
run build $R/tree "make -j16 all efsd test-bins"
[ "$(tail -1 $R/rc.txt)" = "build 0" ] || { echo BUILDFAIL; exit 1; }
for b in efsd efs-fuse efs-mgmt; do f=$R/tree/$b; [ -x $f ] || f=$R/tree/bin/$b; echo "BUILD $H $($f --version | head -1) $(sha256sum $f | cut -c1-16)"; done
export EFS_RDMA_DEV=mlx5_0; unset EFS_TRANSPORT
run declaration_gate $R/tree ./tests/test_declaration_gate
[ -z "$SMALL" ] || { echo P1XDONE; exit 0; }
run rdma_xprt $R/tree ./tests/test_rdma_xprt
for m in normal chain interrupt tcp-violation deadline burst burst-asym return-pair return-four churn; do
    run segmented-$m $R/tree "./tests/test_rdma_segmented $m"; done
unset EFS_RDMA_DEV; export EFS_TRANSPORT=tcp
# readindex_pair, host_outbox, raft_ack_window and stage_evict_lru are cited from the AddressSanitizer list
for t in kv_key_prefix k594_send_copy sanitizer_gate; do run $t $R/tree "python3 tests/test_$t.py"; done
run k236-recovery $R/tree "python3 tests/test_k236_cross_mount.py --recovery --unknown-outcome --idle-requests --fenced-resume --fenced-barrier"
run k236-shared-writes $R/tree "python3 tests/test_k236_cross_mount.py --concurrent-shared-writes"
vg=$HOME/.local/valgrind-3.28.0
for t in rdma_memcheck leak_gate; do run $t $R/tree "PATH=$vg/bin:\$PATH CPATH=$vg/include python3 tests/test_$t.py"; done
run faultbuild $R/faults "make -j16 fault-gate-bins"
for t in k252_mounted k249_close_slot_put; do run $t $R/faults "python3 tests/test_$t.py"; done
if git clone -q ~/orcd/scratch/efs/efs-src.git $R/clone && (cd $R/clone && git checkout -q "$(git -c user.name=level2 -c user.email=level2@localhost commit-tree origin/src/$C-tree -m "tree of $C")"); then
    run efs_build $R/clone "python3 tests/test_efs_build.py"; else echo "efs_build CLONEFAIL"; fi
echo P1XDONE
