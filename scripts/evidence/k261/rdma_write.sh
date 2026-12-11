#!/bin/bash
# rdma_write.sh ID SIZE   on the client host (fcstor006): efs-bench writes SIZE bytes (1 worker, 1 MiB write() calls, then
# the writeback sync) to /bench-data-ID-w0/payload through the library, no FUSE. Prints the client probe line and wall time.
id=$1 size=${2:-10G}
cd ~/k261-split-20261209/probe || exit 1
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2
# efs-bench has no FUSE write admission/drain: above 256 MiB its writer fails EIO without these
export EFS_DCACHE_HARD_BYTES=${EFS_DCACHE_HARD_BYTES:-4294967296} EFS_DCACHE_DRAIN_BYTES=${EFS_DCACHE_DRAIN_BYTES:-1073741824}
out=$HOME/k261-split-20261209/run-$id.err
t0=$(date -u +%FT%T.%3N)
timeout 300 ./efs-bench 172.16.223.57:21991 --size $size --io-size 1M --workers 1 --id $id 2> $out | grep -E "^BENCH_"
echo "start=$t0 end=$(date -u +%FT%T.%3N)"
grep "k261probe client final" $out | sed 's/^[^ ]* //'
grep -vE "RDMA counters|k261probe" $out | head -n 5
