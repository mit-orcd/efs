#!/usr/bin/env bash
# K350 start-up warning, end to end, and what the mount options show per layout.
#   warn.sh OLD_BUILD_TREE NEW_BUILD_TREE      (run as a user with passwordless sudo)
# One efsd on two roots: one on a loop XFS image, one beside it on the host filesystem.
set -euo pipefail
OLD=$1 NEW=$2
R=${3:-/data1/efs/runs/k350e}
PORT=${PORT:-24800}
mkdir -p "$R/mnt" "$R/plain"
cd "$R"
P=
cleanup() {
    [ -z "$P" ] || kill "$P" 2>/dev/null || true
    wait
    cd /
    sudo umount "$R/mnt" 2>/dev/null || true
    rm -r "$R"
}
trap cleanup EXIT
start() { # build tree
    "$1/efsd" 127.0.0.1:$PORT "$R/mnt/s,$R/plain/s" --quota 1G --discovery-port 0 > efsd.log 2>&1 &
    P=$!
    sleep 4
    echo "  log: $(grep -E 'striped|alignment' efsd.log || echo 'no stripe line')"
    { "$1/efs-mgmt" status 127.0.0.1:$PORT 2>/dev/null || true; } | grep -A3 'node 1:' | sed 's/^/  status: /'
    kill "$P"
    wait "$P" 2>/dev/null || true
    P=
}
while IFS='|' read -r name mkfs opts bin; do
    truncate -s 8G img
    sudo mkfs.xfs -q -f ${mkfs:+-d $mkfs} img 2>/dev/null
    sudo mount -o "loop${opts:+,$opts}" img mnt
    sudo chown "$(id -un)" mnt
    rm -rf plain/s
    mkdir mnt/s plain/s
    echo "== $name: mkfs -d '$mkfs', mount -o '${opts:-defaults}'"
    echo "  mountinfo: $(grep " $R/mnt " /proc/self/mountinfo)"
    echo "  xfs_info: $(xfs_info mnt | grep -o 'sunit=[0-9]* *swidth=[0-9]* blks')"
    start "${bin/OLD/$OLD}"
    sudo umount mnt
    rm img
done <<LIST
old binary, striped|su=32k,sw=2||OLD
new binary, striped|su=32k,sw=2||$NEW
new binary, striped, noalign mount|su=32k,sw=2|noalign|$NEW
new binary, image without stripe unit|noalign||$NEW
LIST
