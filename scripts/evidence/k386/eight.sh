#!/bin/sh
# K386: eight copies of test_k122_same_chunk multi8 at once on one disk, then one alone. Run from a built tree
# (make tests/faults/efsd efs-fuse efs-mgmt). usage: EFS_STORE_ROOT=/data1/NN/<run>/store [EFS_MOUNT_ROOT=/tmp/efs/mounts/<run>]
#   sh scripts/evidence/k386/eight.sh /data1/NN/<run>/tmp
# On the trace branch add EFS_RPC_PROF=1 EFS_PUT_TICKET_DBG=1 K122_KEEP=1; each run directory then holds trace.log.
W=${1:?work directory}
drv="python3 scripts/evidence/task-gb/same_chunk_writers.py 4 multi 0 --count 60 --chunks 8 --max-call 8 --check"
failed=0
record() {
    printf '%s\n' "$2" > "$W/$1.rc" || failed=1
    # A timing line precedes the content and replica checks. Require all three.
    if ! awk '
        /^longest call / {print FILENAME ":" $0}
        /^longest call .*: PASS$/ {timing++}
        /^final content check: PASS / {content++}
        /^replicas identical: PASS$/ {replicas++}
        /NOTRUN|FAIL/ {bad=1}
        END {exit (bad || timing!=1 || content!=1 || replicas!=1)}
    ' "$W/$1.out" || [ "$2" -ne 0 ]; then
        echo "$1 failed or incomplete (exit $2), see $W/$1.out" >&2
        failed=1
    fi
}

# Finish setup before launching any child. Keep PIDs in launch order.
for name in c1 c2 c3 c4 c5 c6 c7 c8 solo; do
    mkdir -p "$W/$name" || exit 1
done
set --
for i in 1 2 3 4 5 6 7 8; do
    TMPDIR="$W/c$i" $drv > "$W/c$i.out" 2>&1 &
    set -- "$@" "$!"
done
i=1
for pid do
    rc=0
    wait "$pid" || rc=$?
    record "c$i" "$rc"
    i=$((i+1))
done

echo "alone:"
rc=0
TMPDIR="$W/solo" $drv > "$W/solo.out" 2>&1 || rc=$?
record solo "$rc"
exit "$failed"
