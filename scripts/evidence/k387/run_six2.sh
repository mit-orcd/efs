#!/bin/bash
# K387: sixrev and its no-starve control, alternating, four each; then probe + kept all_starved, 24 copies, with the
# destroy lines. fcstor only. Usage: run_six2.sh RUN SIX_TREE ARM_TREE (both built, with tests/faults/efsd).
# SIX_TREE: member_listener.py lines, destroyed_line.py, sixrev.py. ARM_TREE: probe_only.py, kept_request.py,
# member_listener.py lines, destroyed_line.py.
RUN=$1 SIX=$2 ARM=$3
export EFS_TRANSPORT=tcp K106_KEEP=1 LD_LIBRARY_PATH=$HOME/efs/libfuse/3.18.3/lib EFS_MOUNT_ROOT=/tmp/efs/mounts/$RUN EFS_EVIDENCE_REUSE=1
mkdir -p "$EFS_MOUNT_ROOT"
for n in 1 2 3 4; do
    for arm in rev ctl; do
        d=/data1/02/$RUN/$arm-$n
        mkdir -p "$d"
        extra=; [ $arm = ctl ] && extra=SIXREV_CONTROL=1
        (cd "$SIX" && env $extra EFS_STORE_ROOT=$d TMPDIR=$d EFS_EVIDENCE_PORTS=21000-21199 timeout 600 python3 tests/test_k106_sixrev.py sixcut >"$d/test.out" 2>&1)
        echo "$arm $n rc=$? $(grep -oE 'failed calls.*|AssertionError.*' "$d/test.out" | head -1 | cut -c1-220)"
    done
done
bash "$(dirname "$0")/run8x3.sh" /data1/01/$RUN "$ARM"
for d in /data1/01/$RUN/arm-*; do
    echo "$(basename $d) $(tail -1 $d/test.out) slot=$(cat $d/*/c-*/mnt*.log $d/c-*/mnt*.log 2>/dev/null | grep -c 'checkout deadline reached') destroy=$(cat $d/*/c-*/mnt*.log $d/c-*/mnt*.log 2>/dev/null | grep -c k387-destroy)"
done
echo DONE
