R=/data1/06/k401d
say() { echo "$*" >> $R/out4; }; stop() { say "STOP: $*"; say DONE; exit 1; }
export PYTHONDONTWRITEBYTECODE=1 EFS_STORE_ROOT=$R/store TMPDIR=/tmp/efs/mounts/k401d PATH=$R/bin:$PATH EFS_EVIDENCE_PORTS=19300-19399 EFS_EVIDENCE_REUSE=1
F=$HOME/efs/libfuse/3.18.3; export EFS_FUSE_PREFIX=$F LIBFUSE_PREFIX=$F LD_LIBRARY_PATH=$F/lib:$F/lib64
IP=$(ip -4 -o addr show ibs1f0 | awk '{split($4,a,"/"); print a[1]}')
S=scripts/evidence/task-gb/same_chunk_writers.py
git clone -q -b src/f6cfa91a1930-tree $HOME/orcd/scratch/efs/efs-src.git $R/base && cd $R/base || stop clone
make -j16 FUSE_ROOTS=$F all efsd efs-mgmt tests/faults/efsd > $R/build-base.log 2>&1 || stop build-base
git clone -q $R/base $R/base-rdma && cd $R/base-rdma || stop clone-rdma
sed -i "s/^HOST = '127.0.0.1'/HOST = '$IP'/" tests/k33_daemons.py
make -j16 FUSE_ROOTS=$F all efsd efs-mgmt tests/faults/efsd > $R/build-base-rdma.log 2>&1 || stop build-base-rdma
for d in $R/base-rdma $R/tree-rdma; do sed -i "s/env\['EFS_TRANSPORT'\] = 'tcp'/env['EFS_TRANSPORT'] = 'rdma'/" $d/$S && grep -q "= 'rdma'" $d/$S || stop "rdma edit $d"; done
say "built base efs-fuse $(sha256sum $R/base/efs-fuse | cut -c1-16)"
for x in tcp rdma; do
  for m in whole 4k-same 4k-disjoint multi8-1w multi2; do
    for t in tree base; do d=$t; [ $x = rdma ] && d=$t-rdma
      ( cd $R/$d && EFS_TRANSPORT=$x EFS_RDMA_DEV=mlx5_2 timeout 900 /usr/bin/python3 tests/test_k122_same_chunk.py $m ) > $R/log/$d-k122-$m.log 2>&1 < /dev/null
      say "$x $d $m rc=$? $(tail -n 1 $R/log/$d-k122-$m.log | cut -c1-140)"
    done
  done
done
say "mounts left $(grep -c k401d /proc/mounts)"
say DONE
