#!/usr/bin/env bash
# K350 aging on a file-backed XFS. Run as a user with passwordless sudo:
#   run.sh fill|churn|mixed|holes|sea [WORKDIR]
#   SRC=<built tree> run.sh cluster [WORKDIR]
# holes builds the free space directly: HOLE (20 blocks) extents at misaligned starts in one
# preallocated file, DOSES of them; then the same image with -o noalign and with extsize hints.
# sea fills SEA 68 KiB files, then unlinks cumulative fractions (FRACS) of them.
# cluster runs three members on the image (CYCLES, PER, LIVE: see cluster.py).
# Env: MKFS_D (default su=32k,sw=2), MNT_OPTS, EXTSIZE (xfs_io value on the directory),
#      IMG_GB (8), AGS (4), ROUNDS (8), LIVE (16000 68 KiB files), SMALL (6000), KEEP=1.
set -euo pipefail
recipe=$1
W=${2:-/data1/efs/runs/k350}
here=$(cd "$(dirname "$0")" && pwd)
LIVE=${LIVE:-16000} SMALL=${SMALL:-6000} ROUNDS=${ROUNDS:-8}
T=/sys/kernel/tracing
EV=$T/events/xfs/xfs_alloc_cur_check/enable
mkdir -p "$W/mnt"
img=$W/$recipe.img
rm -f "$img"
truncate -s "${IMG_GB:-8}G" "$img"
loop=$(sudo losetup --direct-io=on -f --show "$img")
cleanup() {
    cd /
    echo 0 | sudo tee "$EV" >/dev/null
    mountpoint -q "$W/mnt" && sudo umount "$W/mnt"
    sudo losetup -d "$loop"
    [ "${KEEP:-0}" = 1 ] || rm -f "$img"
}
trap cleanup EXIT
# xfs events carry the kernel dev_t: major << 20 | minor
kdev=$(($(stat -c '0x%t' "$loop") << 20 | $(stat -c '0x%T' "$loop")))
sudo mkfs.xfs -q -f -d "${MKFS_D:-su=32k,sw=2},agcount=${AGS:-4}" "$loop" 2>&1 | grep -v -i -e 'AG size' -e 'problems by' -e 'an AG size' || true
up() { sudo mount ${MNT_OPTS:+-o "$MNT_OPTS"} "$loop" "$W/mnt"; }
up
sudo chown "$(id -un)" "$W/mnt"
d=$W/mnt/d
mkdir "$d"
[ -z "${EXTSIZE:-}" ] || xfs_io -c "extsize $EXTSIZE" "$d"
echo "recipe=$recipe mkfs=${MKFS_D:-su=32k,sw=2} mount=${MNT_OPTS:-default} extsize=${EXTSIZE:-none} kernel=$(uname -r)"
grep " $W/mnt " /proc/mounts
py() { python3 -I "$here/k350.py" "$@"; }
point() {
    sync
    echo "== $1 live68=$(find "$d" -name 'f.*' | wc -l) small=$(find "$d" -name 's.*' | wc -l)"
    py "${2:-probe}" "$d" 1000
    # allocator records examined per create, traced apart from the timed pass
    echo | sudo tee "$T/trace" >/dev/null
    echo "dev == $kdev" | sudo tee "${EV%enable}filter" >/dev/null
    echo 1 | sudo tee "$EV" >/dev/null
    py "${2:-probe}" "$d" 200 >/dev/null
    echo 0 | sudo tee "$EV" >/dev/null
    echo 0 | sudo tee "${EV%enable}filter" >/dev/null
    sudo cat "$T"/per_cpu/cpu*/stats | awk '/^entries:|^overrun:/ {n += $2} END {printf "cur_check_per_create=%.0f\n", n / 200}'
    sudo umount "$W/mnt"
    echo -n "ag0 "
    sudo xfs_db -r -c 'freesp -d -a 0' "$loop" | py freesp
    up
}
case $recipe in
fill)
    for i in 1 2 3 4 5 6; do
        py fill "$d" $((LIVE * i / 5))
        point "step$i"
    done ;;
churn | mixed)
    py fill "$d" "$LIVE"
    point round0
    for i in $(seq 1 "$ROUNDS"); do
        py delete "$d" 0.5 "$i"
        [ "$recipe" = churn ] || py small "$d" "$SMALL"
        py fill "$d" "$LIVE"
        point "round$i"
    done ;;
holes)
    xfs_io -f -c "falloc 0 $((${BIG_MB:-3800}))m" "$d/big"
    have=0
    for n in ${DOSES:-0 2000 5000 10000 20000 30000}; do
        py punch "$d/big" "$have" "$n" "${HOLE:-20}"
        have=$n
        point "holes$n"
    done
    for h in ${HINTS:-96k 128k}; do
        xfs_io -c "extsize $h" "$d"
        point "extsize-$h"
        xfs_io -f -c 'pwrite -q 0 68k' "$d/kept"
        echo "extsize=$h kept_kib_for_68k=$(du -k "$d/kept" | cut -f1)"
        rm "$d/kept"
    done
    xfs_io -c "extsize 0" "$d"
    MNT_OPTS=noalign
    sudo umount "$W/mnt"
    up
    grep " $W/mnt " /proc/mounts
    xfs_info "$W/mnt" | grep sunit
    point noalign ;;
sea)
    py empty "$d" 1000
    py fill "$d" "${SEA:-150000}"
    point full
    point full-oldinode probeold
    i=0
    for f in ${FRACS:-0.0001 0.0009 0.009 0.5}; do
        i=$((i + 1))
        py delete "$d" "$f" "$i"
        point "del$f"
        point "del$f-oldinode" probeold
    done ;;
cluster)
    export W loop T EV kdev here
    for i in 0 1 2 3; do mkdir "$W/mnt/probe$i"; done
    rm -rf "$W/work"
    mkdir -p "$W/mnt/stores" "$W/work" /data1/efs/mounts/k350
    # probe every group: one directory was made per group
    point() {
        sync
        sudo fstrim "$W/mnt"
        for i in 0 1 2 3; do
            python3 -I "$here/k350.py" probe "$W/mnt/probe$i" 250
            echo | sudo tee "$T/trace" >/dev/null
            echo "dev == $kdev" | sudo tee "${EV%enable}filter" >/dev/null
            echo 1 | sudo tee "$EV" >/dev/null
            python3 -I "$here/k350.py" probe "$W/mnt/probe$i" 100 >/dev/null
            echo 0 | sudo tee "$EV" >/dev/null
            echo 0 | sudo tee "${EV%enable}filter" >/dev/null
            sudo cat "$T"/per_cpu/cpu*/stats | awk '/^entries:|^overrun:/ {n += $2} END {printf "cur_check_per_create=%.0f\n", n / 100}'
        done
        df --output=used -h "$W" | tail -1
    }
    export -f point
    EFS_STORE_ROOT=$W/mnt/stores python3 "$here/cluster.py" "$SRC" "$W/work" /data1/efs/mounts/k350
    rmdir /data1/efs/mounts/k350
    rm -rf "$W/work"
    sudo umount "$W/mnt"
    for a in 0 1 2 3; do
        echo -n "ag$a "
        sudo xfs_db -r -c "freesp -d -a $a" "$loop" | py freesp
    done
    up ;;
*) echo "unknown recipe $recipe" >&2; exit 2 ;;
esac
