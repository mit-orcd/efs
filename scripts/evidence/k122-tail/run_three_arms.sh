#!/bin/bash
# The run of docs/status/2026-12/k122-tail-102-20261228.md, as run on fcstor003 (it used split.py and tail.py patches, now folded into same_chunk_writers.py here).
D=/data1/12/k102g-71f6ff7dbf91; O=$D/out.w5; : > $O; say() { echo "$*" >> $O; }; stop() { say "STOP $*"; say DONE; exit 1; }
F=$HOME/efs/libfuse/3.18.3; export PYTHONDONTWRITEBYTECODE=1 EFS_FUSE_PREFIX=$F LIBFUSE_PREFIX=$F PKG_CONFIG_PATH=$F/lib/pkgconfig LD_LIBRARY_PATH=$F/lib64:$F/lib
export EFS_STORE_ROOT=$D/store TMPDIR=/tmp/efs/mounts/k102g EFS_MOUNT_ROOT=/tmp/efs/mounts/k102g EFS_EVIDENCE_PORTS=19300-19399 EFS_EVIDENCE_REUSE=1
SRC=$(readlink -f $HOME/orcd/scratch/efs/efs-src.git); git init -q $D/b9dd && cd $D/b9dd && git fetch -q --depth 1 file://$SRC refs/heads/src/9dd05fa6d485-tree && git checkout -qf FETCH_HEAD || stop fetch
IP=$(ip -4 -o addr show ibs1f0 | awk '{split($4,a,"/"); print a[1]}'); S=scripts/evidence/task-gb/same_chunk_writers.py
sed -i "s/^HOST = '127.0.0.1'/HOST = '$IP'/" tests/k33_daemons.py; sed -i "s/env\['EFS_TRANSPORT'\] = 'tcp'/env['EFS_TRANSPORT'] = 'rdma'/" $S; grep -q "= 'rdma'" $S || stop rdma-edit
timeout 1800 make -j12 FUSE_ROOTS=$F all efsd efs-mgmt tests/faults/efsd > $D/log/build-b9dd.log 2>&1 || stop build-b9dd
python3 - $D/b9dd/$S < $D/split.py || stop split
for d in r101 b9dd h1029; do python3 - $D/$d/$S < $D/tail.py || stop "tail $d"; done
say "load before $(cut -d' ' -f1-3 /proc/loadavg) efsd=$(pgrep -cx efsd)"
one() { d=$1; k=$2; l=$(cut -d' ' -f1 /proc/loadavg); ( cd $D/$d && EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2 timeout 900 python3 tests/test_k122_same_chunk.py whole ) > $D/log/z-$d-$k.log 2>&1 < /dev/null; rc=$?; say "$d $k rc=$rc load=$l $(grep -a '^WMAX' $D/log/z-$d-$k.log) longest=$(grep -a -o '^longest call [0-9.]*' $D/log/z-$d-$k.log | awk '{print $3}') slow=$(grep -ac '^SLOW' $D/log/z-$d-$k.log) $(grep -a -o 'EIO=[0-9]* other_errors=[0-9]*' $D/log/z-$d-$k.log | head -1)"; }
for k in $(seq 1 25); do case $((k % 3)) in 1) o="r101 b9dd h1029";; 2) o="b9dd h1029 r101";; 0) o="h1029 r101 b9dd";; esac; for d in $o; do one $d $k; done; done
say "mounts=$(grep -c k102g /proc/mounts)"; say DONE
