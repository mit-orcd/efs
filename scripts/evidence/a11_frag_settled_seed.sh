#!/usr/bin/env bash
set -euo pipefail
export EFS_TRANSPORT=tcp
l=/tmp/efs/logs/dcf100f2bae4/a11_frag_settled_1218
b=/tmp/efs/bin/dcf100f2bae4
m=/tmp/efs/mounts/a11_frag_settled_1218/writer
trap 'echo $? > "$l/seed.rc"' EXIT
exec > "$l/seed.log" 2>&1
timeout 45 "$b/efs-mgmt" raft-mkfs 10.1.223.65:23813
screen -dmS a11_frag_settled_writer bash -c "exec $b/efs-fuse 10.1.223.65:23813 10.1.223.66:23813 10.1.223.67:23813 $m -f > $l/writer.log 2>&1"
for i in $(seq 1 40); do mountpoint -q "$m" && break; sleep 1; done
mountpoint -q "$m"
for length in 1 4095 4096 4097 16384 23552 115712 1048576; do
    timeout 45 python3 "$l/pairs.py" "$m" create "$length"
done > "$l/manifest"
