H=$HOME/orcd/scratch/efs/k527; R=/data1/05/k527-bca85; L=$H/fclog
export EFS_STORE_ROOT=$R TMPDIR=$R/tmp EFS_MOUNT_ROOT=/tmp/efs/mounts
for l in $HOME/efs/libfuse/3.18.3/lib64 $HOME/efs/libfuse/3.18.3/lib; do [ -e $l/libfuse3.so.3 ] && export LD_LIBRARY_PATH=$l; done
start=$SECONDS
for i in $(seq 8); do
  for n in devel trial join; do
    timeout 900 python3 $H/k527_cell.py $H/fc-$n 1 > $L/r$i-$n.log 2>&1
    echo "RESULT round=$i arm=$n rc=$? $(grep -m1 ^ROUND $L/r$i-$n.log | cut -c7-)"
  done
  [ $((SECONDS - start)) -gt 3300 ] && break
done
echo ALLDONE
