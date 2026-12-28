#!/bin/bash
# The 1.0.2 guard on one fcstor host. usage: run.sh RUN SCRIPT_REF HEAD_REF build|trial|tcp-and-rdma LOGNAME
# RUN names the store directory /data1/02/RUN and the two trees. Deletes nothing.
set -u
RUN=$1 S=$2 H=$3 what=$4 name=${5:-log}
R=/data1/02/$RUN; L=$R/$name; T=$HOME/orcd/scratch/efs/src/$RUN; G=$HOME/orcd/scratch/efs/efs-src.git
mkdir -p $R/tmp $L /tmp/efs/mounts/$RUN
export EFS_STORE_ROOT=$R TMPDIR=$R/tmp EFS_MOUNT_ROOT=/tmp/efs/mounts/$RUN
unpack() { [ -e $1/Makefile ] || { mkdir -p $1 && git -C $G archive $2 | tar -x -C $1; }; }
if [ $what = build ]; then
  unpack $T/script $S || exit 1
  for p in "base 156e831bb7bd" "head $H"; do set -- $p
    unpack $T/$1 $2 || exit 1
    (cd $T/$1 && timeout 1200 make -j24 all > $R/build-$1.log 2>&1) || { echo BUILD FAIL $1; tail -5 $R/build-$1.log; exit 1; }
    echo "built $1 $2"
  done
  gcc --version | head -1; echo BUILD OK; exit
fi
guard=$T/script/scripts/evidence/guard102/guard.py
echo "guard.py sha256 $(sha256sum $guard | cut -c1-16); $(uptime); drive: $(findmnt -no SOURCE,FSTYPE /data1/02); idle 30 s:"
python3 -c 'import os,time
d=os.stat("'$R'").st_dev; f=f"/sys/dev/block/{os.major(d)}:{os.minor(d)}/stat"
w=lambda:int(open(f).read().split()[6])*512/1e6
a=w(); time.sleep(30); print(f"  {w()-a:.0f} MB written")'
if [ $what = trial ]; then
  for t in tcp rdma; do
    EFS_TRANSPORT=$t EFS_RDMA_DEV=mlx5_2 timeout 1500 python3 $guard run $T/head 0.05 > $L/$t.log 2>&1
    echo "$t rc=$?"; grep -E '^(CELL|RESULT|binary|cluster|leaders|mount said)|Error|assert' $L/$t.log | cut -c1-220
  done
  echo TRIAL DONE; exit
fi
EFS_RDMA_DEV=mlx5_2 python3 $guard series $T/base $T/head $L; echo SERIES DONE
