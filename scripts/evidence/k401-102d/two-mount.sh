R=/data1/06/k401d
say() { echo "$*" >> $R/out2; }; stop() { say "STOP: $*"; say DONE; exit 1; }
export PYTHONDONTWRITEBYTECODE=1 EFS_STORE_ROOT=$R/store TMPDIR=/tmp/efs/mounts/k401d PATH=$R/bin:$PATH EFS_EVIDENCE_PORTS=19300-19399 EFS_EVIDENCE_REUSE=1
F=$HOME/efs/libfuse/3.18.3; export EFS_FUSE_PREFIX=$F LIBFUSE_PREFIX=$F LD_LIBRARY_PATH=$F/lib:$F/lib64
git clone -q -b src/1772741ec14a-tree $HOME/orcd/scratch/efs/efs-src.git $R/t2 && cd $R/t2 || stop clone
[ "$(git rev-parse --short=12 'HEAD^{tree}')" = 735982c1edae ] || stop tree
# product files are those of the built tree: only the test, the recipe list and the settings page differ
[ "$(git rev-parse HEAD:src HEAD:include)" = "$(git -C $R/tree rev-parse HEAD:src HEAD:include)" ] || stop "product differs"
cp tests/test_k401_remote.py $R/tree/tests/ && cp tests/test_k401_remote.py $R/tree-rdma/tests/ && cp tests/test_make_test_recipe.py tests/test_env_inventory.py $R/tree/tests/ && cp docs/how-it-works/settings.md $R/tree/docs/how-it-works/ || stop copy
for x in tcp rdma; do
  t=tree; [ $x = rdma ] && t=tree-rdma
  ( cd $R/$t && EFS_TRANSPORT=$x EFS_RDMA_DEV=mlx5_2 timeout 1200 /usr/bin/python3 tests/test_k401_remote.py . ) > $R/log/remote2-$x.log 2>&1 < /dev/null
  say "remote $x rc=$? $(tail -n 1 $R/log/remote2-$x.log | cut -c1-300)"
done
cd $R/tree
for f in tests/test_env_inventory.py tests/test_make_test_recipe.py; do /usr/bin/python3 $f > $R/log/re-$(basename $f .py).log 2>&1; say "unit $f rc=$?"; done
make FUSE_ROOTS=$F tests/faults/flock-client > $R/fc.log 2>&1 && timeout 600 /usr/bin/python3 tests/test_k146_unlock_refused_window.py > $R/log/re-k146.log 2>&1 < /dev/null; say "unit k146 rc=$?"
say "mounts left $(grep -c k401d /proc/mounts)"
say DONE
