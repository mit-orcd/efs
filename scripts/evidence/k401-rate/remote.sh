#!/bin/bash
# On the mount host, in a screen (step.sh starts it):
#   remote.sh build RUNDIR SHARED BASE_TREE HEAD_TREE HEAD_ID    both trees and the reader; ends RUNDIR/build.rc
#   remote.sh run   RUNDIR SHARED DEV TCP_BASE TCP_HEAD RDMA_BASE RDMA_HEAD    the driver per transport; ends "DONE"
mode=$1 R=$2 S=$3; shift 3
say() { echo "$*" >> $R/out; }
F=$HOME/efs/libfuse/3.18.3
export PYTHONDONTWRITEBYTECODE=1 LD_LIBRARY_PATH=$F/lib:$F/lib64
if [ $mode = build ]; then
    src=$HOME/orcd/scratch/efs/efs-src.git
    one() {   # ARM TREE ID: the arm's whole source tree is $R/ARM, its binaries at the top
        local d=$R/$1 b f
        mkdir $d && git -C $src archive $2 | tar -x -C $d || return 1
        (cd $d && EFS_FUSE_PREFIX=$F LIBFUSE_PREFIX=$F make -j16 FUSE_ROOTS=$F EFS_GIT_ID=$3 EFS_GIT_DESCRIBE=$3 \
            efsd efs-fuse efs-mgmt > $R/build-$1.log 2>&1) || return 1
        for b in efsd efs-fuse efs-mgmt; do
            f=$d/$b; [ -x $f ] || { f=$d/bin/$b; ln -s bin/$b $d/$b; }
            $f --version 2>/dev/null | grep -q "^$b $3 " || { say "BUILD-MISMATCH $1 $b does not carry $3"; return 1; }
            say "BUILD $1 $b $(sha256sum $f | cut -c1-16) id=$3"
        done
        cp $d/efsd $S/$1/efsd
    }
    one base $1 156e831bb7bd && one head $2 $3 && gcc -O2 -pthread -o $R/cells $R/cells.c >> $R/out 2>&1
    echo $? > $R/build.rc
    exit
fi
export EFS_STORE_ROOT=$R/store TMPDIR=/tmp/efs/mounts/$(basename $R) PATH=$R/bin:$PATH
dev=$1; declare -A eps=([tcp]="$2 $3" [rdma]="$4 $5")
for t in tcp rdma; do
    say "start $t $(date +%T) load $(cut -d' ' -f1-3 /proc/loadavg)"
    timeout 3000 /usr/bin/python3 $R/driver.py $R $S $t ${eps[$t]} $dev > $R/rate-$t.out 2>&1 < /dev/null
    say "$t rc=$? load $(cut -d' ' -f1-3 /proc/loadavg) mounts left $(grep -c /tmp/efs/mounts/$(basename $R) /proc/mounts)"
    for a in base head; do   # end the watchers, and any agent the driver never gave a step
        touch $S/ctl-$t-$a/quit
        for i in 0 1 2; do [ -e $S/ctl-$t-$a/m$i/step-0001 ] || echo end > $S/ctl-$t-$a/m$i/step-0001; done
    done
done
say DONE
