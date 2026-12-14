#!/bin/bash
# K387 proof 1: all_starved, eight copies at once, three rounds per tree. fcstor only (mounts under /tmp/efs/mounts).
# Usage: run8x3.sh RUNDIR TREE... ; RUNDIR is under /data1/NN. Each copy keeps its logs in RUNDIR/<tree>-<round>-<i>.
RUN=$1; shift
export EFS_TRANSPORT=tcp K106_KEEP=1 EFS_MOUNT_ROOT=/tmp/efs/mounts/$(basename "$RUN") LD_LIBRARY_PATH=$HOME/efs/libfuse/3.18.3/lib
mkdir -p "$RUN" "$EFS_MOUNT_ROOT"
for tree in "$@"; do
    name=${tree##*-}
    for r in 1 2 3; do
        for i in 0 1 2 3 4 5 6 7; do
            d=$RUN/$name-$r-$i
            mkdir -p "$d"
            (cd "$tree" && EFS_STORE_ROOT=$d TMPDIR=$d EFS_EVIDENCE_PORTS=$((20000 + i * 100))-$((20099 + i * 100)) EFS_EVIDENCE_REUSE=1 \
                timeout 600 python3 tests/test_k106_accept_starved.py all_starved >"$d/test.out" 2>&1; echo "rc=$?" >>"$d/test.out") &
        done
        wait
        echo "$name round $r done $(date +%T)"
    done
done
echo DONE
