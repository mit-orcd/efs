#!/bin/sh
# K386: eight copies of test_k122_same_chunk multi8 at once on one disk, then one alone. Run from a built tree
# (make tests/faults/efsd efs-fuse efs-mgmt). usage: EFS_STORE_ROOT=/data1/NN/<run>/store [EFS_MOUNT_ROOT=/tmp/efs/mounts/<run>]
#   sh scripts/evidence/k386/eight.sh /data1/NN/<run>/tmp
# On the trace branch add EFS_RPC_PROF=1 EFS_PUT_TICKET_DBG=1 K122_KEEP=1; each run directory then holds trace.log.
W=${1:?work directory}
drv="python3 scripts/evidence/task-gb/same_chunk_writers.py 4 multi 0 --count 60 --chunks 8 --max-call 8 --check"
for i in 1 2 3 4 5 6 7 8; do mkdir -p "$W/c$i"; TMPDIR="$W/c$i" $drv > "$W/c$i.out" 2>&1 & done
wait
grep -H "longest call" "$W"/c[1-8].out
mkdir -p "$W/solo"; echo "alone:"; TMPDIR="$W/solo" $drv | grep "longest call"
