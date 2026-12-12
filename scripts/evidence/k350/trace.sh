#!/usr/bin/env bash
# K350: allocator events of one new 68 KiB file on an image with 30,000 misaligned 20-block
# free extents. Run beside run.sh and k350.py, as a user with passwordless sudo.
set -euo pipefail
W=${1:-/data1/efs/runs/k350}
here=$(cd "$(dirname "$0")" && pwd)
T=/sys/kernel/tracing
DOSES=30000 HINTS=" " IMG_GB=16 KEEP=1 "$here/run.sh" holes "$W" > /dev/null
loop=$(sudo losetup --direct-io=on -f --show "$W/holes.img")
cleanup() {
    cd /
    echo 0 | sudo tee $T/events/xfs/enable > /dev/null
    sudo umount "$W/mnt"
    sudo losetup -d "$loop"
    rm -f "$W/holes.img"
}
trap cleanup EXIT
sudo mount "$loop" "$W/mnt"
echo | sudo tee $T/trace > /dev/null
for e in $(sudo ls $T/events/xfs | grep -E '^xfs_alloc_'); do
    echo 1 | sudo tee "$T/events/xfs/$e/enable" > /dev/null
done
python3 -I "$here/k350.py" probe "$W/mnt/d" 1
echo 0 | sudo tee $T/events/xfs/enable > /dev/null
sudo cat $T/trace | grep python3- | sed 's/.*: xfs_/xfs_/' | head -40
