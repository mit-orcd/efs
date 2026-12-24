H=$HOME/orcd/scratch/efs/k527; R=/data1/05/k527-bca85; L=$H/fclog
export EFS_STORE_ROOT=$R TMPDIR=$R/tmp EFS_MOUNT_ROOT=/tmp/efs/mounts EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2 IP=172.16.223.57
for l in $HOME/efs/libfuse/3.18.3/lib64 $HOME/efs/libfuse/3.18.3/lib; do [ -e $l/libfuse3.so.3 ] && export LD_LIBRARY_PATH=$l; done
for w in 1 4; do
  WRITERS=$w WARM=60 PROBES=2 timeout 400 python3 $H/k527_cell.py $H/fc-devel 1 > $L/rcal-w$w.log 2>&1
  echo "RCAL writers=$w rc=$? $(grep -m1 ^ROUND $L/rcal-w$w.log | cut -c1-700)"
done
echo DONE
