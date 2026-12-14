#!/bin/bash
# K387 proof 1 on the diagnostic build: all_starved, eight copies at once, three rounds per tree, the trees
# alternating by round. fcstor only: copy i keeps its stores and logs on /data1/0(i+1)/<run>/<arm>-<round>-<i>.
# Usage: run_alternating.sh RUN ARM=TREE...
RUN=$1; shift
export EFS_TRANSPORT=tcp K106_KEEP=1 EFS_MOUNT_ROOT=/tmp/efs/mounts/$RUN LD_LIBRARY_PATH=$HOME/efs/libfuse/3.18.3/lib
mkdir -p "$EFS_MOUNT_ROOT"
for r in ${ROUNDS:-1 2 3}; do
    for a in "$@"; do
        arm=${a%%=*} tree=${a#*=}
        for i in 0 1 2 3 4 5 6 7; do
            d=/data1/0$((i + 1))/$RUN/$arm-$r-$i
            mkdir -p "$d"
            (cd "$tree" && EFS_STORE_ROOT=$d TMPDIR=$d EFS_EVIDENCE_PORTS=$((20000 + i * 100))-$((20099 + i * 100)) EFS_EVIDENCE_REUSE=1 \
                timeout 600 python3 tests/test_k106_accept_starved.py all_starved >"$d/test.out" 2>&1; echo "rc=$?" >>"$d/test.out") &
        done
        wait
        echo "$arm round $r done $(date +%T)"
    done
done
echo DONE
