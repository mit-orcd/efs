#!/bin/bash
# 1.0.4 release run, the old-store cell: cell.py with v1.0.3-alpha (cb0b11071875) as the writer and COMMIT as the reader,
# through the gate's harness (hold, both trees from git archive, a screen, kept logs). COMMIT must hold this directory.
# Usage: part.sh COMMIT [HOST]
. "$(dirname "$0")/../gate101/common.sh"
bash "$GATE_SEND" cb0b11071875 >/dev/null || gate_fail "the 1.0.3 tree was not sent; nothing was started"
body() {
    local old=cb0b11071875 src=$HOME/orcd/scratch/efs/efs-src.git rc=0
    mkdir $D/old || return 1
    git -C $src archive 53f32962136e | tar -x -C $D/old || return 1
    git -C $src -c core.quotepath=false ls-tree -r 53f32962136e -- Makefile include src deps tests scripts | gate_tree_check $D/old || return 1
    (cd $D/old && make -j16 EFS_GIT_ID=$old EFS_GIT_DESCRIBE=$old all efsd > $D/old-build.log 2>&1) || return 1
    make -j16 all efsd > $D/build.log 2>&1 || return 1
    gate_build_check $D/old $old base && gate_build_check $T $C plain || return 1
    export EFS_MOUNT_ROOT=$MROOT EFS_TEST_HOST=$RDMA_IP
    case $STORE in /data1/[0-9][0-9]/*) export EFS_MOUNT_ROOT=/tmp/efs/mounts/p$RUNID ;; esac   # D117
    mkdir -p $EFS_MOUNT_ROOT
    python3 scripts/evidence/upgrade104/cell.py $D/old $T || rc=$?
    cp $STORE/upgrade104-*/client.log $D/ 2>/dev/null
    for i in 1 2 3; do cp $STORE/upgrade104-*/n$i/log/efsd.log $D/efsd-n$i.log 2>/dev/null; done
    [ $rc -eq 2 ] && { echo "cell.py NOTRUN: see log.txt" > $D/notrun.txt; return 3; }
    return $rc
}
case "${2:-}" in "") HOST_ARG=fcstor003 ;; *) HOST_ARG=$2; set -- "$1" ;; esac
gate_main p104up "$HOST_ARG" cluster 10 "1.0.4: a store written by 1.0.3 opens under the release commit" body "$@"
