#!/bin/bash
# p1x.sh S: after p1 on fstor007: p1c's 12 items p1 left NOTRUN, p1b's 3 lines, K629. Each once. Removes nothing.
set -u
S=$1 C=${1:0:12}
R=/data1/efs/runs/104p1x-c60d M=/data1/efs/mounts/104p1x
[ ! -e $R/tree ] || { echo "NOTRUN $R/tree exists"; exit 2; }
mkdir -p $R/tree $R/faults $R/stores $R/tmp $M || exit 2
git -C ~/orcd/scratch/efs/efs-src.git archive src/$C-tree | tar -x -C $R/tree || exit 2
git -C ~/orcd/scratch/efs/efs-src.git archive src/$C-tree | tar -x -C $R/faults || exit 2
export EFS_GIT_ID=$C EFS_GIT_DESCRIBE=$C EFS_GIT_BRANCH=gate101 EFS_SOURCE_ID=$S PYTHONDONTWRITEBYTECODE=1
export EFS_STORE_ROOT=$R/stores TMPDIR=$R/tmp EFS_MOUNT_ROOT=$M
H=$(hostname -s)
run() { # name dir cmd
    echo "$(date +%s) start $1 $H" >>$R/times.txt
    rc=0; (cd $2 && timeout 1500 bash -c "$3") </dev/null >$R/$1.log 2>&1 || rc=$?
    echo "$(date +%s) end $1 $H" >>$R/times.txt; echo "$1 $rc" | tee -a $R/rc.txt; }
export EFS_TRANSPORT=tcp
run build $R/tree "make -j16 all efsd test-bins tests/test_declaration_gate tests/test_rdma_xprt tests/test_rdma_segmented" || true
[ "$(tail -1 $R/rc.txt)" = "build 0" ] || { echo BUILDFAIL; exit 1; }
for b in efsd efs-fuse efs-mgmt; do f=$R/tree/$b; [ -x $f ] || f=$R/tree/bin/$b; echo "BUILD $H $($f --version | head -1) $(sha256sum $f | cut -c1-16)"; done
export EFS_RDMA_DEV=mlx5_0; unset EFS_TRANSPORT
i=0; for c in ./tests/test_declaration_gate ./tests/test_rdma_xprt; do run verbs-$i $R/tree "$c"; i=$((i+1)); done
for m in normal interrupt tcp-violation deadline burst burst-asym churn; do run verbs-$i $R/tree "./tests/test_rdma_segmented $m"; i=$((i+1)); done
unset EFS_RDMA_DEV; export EFS_TRANSPORT=tcp
pass=0
for k in $(seq 1 10); do [ $pass -ge 3 ] && break
    run k136-$k $R/tree "python3 tests/test_k136_removed_parent.py"
    if grep -qF "K136 removed parent: PASS" $R/k136-$k.log && [ "$(tail -1 $R/rc.txt)" = "k136-$k 0" ]; then pass=$((pass+1))
    elif ! grep -qw NOTRUN $R/k136-$k.log; then echo "k136 FAIL at run $k"; break; fi
done
echo "k136: $pass passed of $k runs looked at"
if git clone -q ~/orcd/scratch/efs/efs-src.git $R/clone && (cd $R/clone && git checkout -q "$(git -c user.name=gate101 -c user.email=gate101@localhost commit-tree src/$C-tree -m "tree of $C")"); then
    run efsbuild $R/clone "python3 tests/test_efs_build.py"; else echo "efsbuild CLONEFAIL"; fi
vg=$HOME/.local/valgrind-3.28.0
run rdmamemcheck $R/tree "PATH=$vg/bin:\$PATH CPATH=$vg/include python3 tests/test_rdma_memcheck.py"
run k629 $R/tree "python3 tests/test_k629_mkfs_formed.py"
run faultbuild $R/faults "make -j16 fault-gate-bins"
for t in k249_close_slot_put k252_mounted k161_fault_hooks; do run $t $R/faults "python3 tests/test_$t.py"; done
echo P1XDONE
