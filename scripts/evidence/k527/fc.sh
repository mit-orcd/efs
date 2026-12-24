# fcstor arm: fc.sh build | cal
H=$HOME/orcd/scratch/efs/k527; R=/data1/05/k527-bca85; G=$HOME/orcd/scratch/efs/efs-src.git; L=$H/fclog
mountpoint -q /data1/05 || { echo "/data1/05 not mounted"; exit 1; }
mkdir -p $R/tmp $L /tmp/efs/mounts || { echo "cannot create under $R"; exit 1; }
export EFS_STORE_ROOT=$R TMPDIR=$R/tmp EFS_MOUNT_ROOT=/tmp/efs/mounts
for l in $HOME/efs/libfuse/3.18.3/lib64 $HOME/efs/libfuse/3.18.3/lib; do [ -e $l/libfuse3.so.3 ] && export LD_LIBRARY_PATH=$l; done
if [ $1 = build ]; then
  for p in devel:f0aa06f2bd trial:0161371fef join:f91fb7b164; do
    n=${p%:*}; T=$H/fc-$n; [ -e $T ] && { echo exists $T; continue; }; mkdir $T
    git -C $G archive ${p#*:} | tar -x -C $T || exit 1
    (cd $T && patch -p1 < $H/dbg.patch > $L/patch-$n.log && python3 $H/peak.py && make -j32 FUSE_ROOTS=$HOME/efs/libfuse EFS_GIT_ID=${p#*:} all efsd tests/faults/efsd > $L/build-$n.log 2>&1) && echo BUILD ok $n || echo BUILD FAIL $n
  done
else
  WHOLE=1 WARM=90 timeout 600 python3 $H/k527_cell.py $H/fc-devel 1 > $L/cal-devel.log 2>&1
  echo "CAL rc=$? $(grep -m1 ^ROUND $L/cal-devel.log | cut -c7-)"
fi
