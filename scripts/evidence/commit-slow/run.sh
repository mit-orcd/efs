#!/bin/bash
# usage: run.sh RUN_DIR TREE   TREE: devel 99b14b1145ca built with switch.patch applied. RUN_DIR holds this folder's files.
# 5 rounds of three arms on one binary, order rotated; a fresh aged cluster per run.
set -u
R=$1; T=$2; F=$HOME/efs/libfuse/3.18.3
export LD_LIBRARY_PATH=$F/lib EFS_FUSE_PREFIX=$F EFS_MOUNT_ROOT=/tmp/efs/mounts/cs-e9560c64
uptime; mkdir -p $R/pr
for r in 1 2 3 4 5; do
  case $((r % 3)) in 1) order="plain single hold";; 2) order="single hold plain";; *) order="hold plain single";; esac
  for a in $order; do
    d=$a$r; sw=$a; [ $a = plain ] && sw=; mkdir -p $R/t/$d $R/s/$d
    EFS_SW_ADMIT=$sw RATE_WAIT=60 RATE_LEAD1=1 TMPDIR=$R/t/$d EFS_STORE_ROOT=$R/s/$d timeout -k 15 300 python3 $R/rate.py $T 512 > $R/pr/$d.log 2>&1 || echo "$d FAILED: $(grep -E 'Error' $R/pr/$d.log | tail -1 | cut -c1-200)"
    python3 $R/singles.py $R $d; sync; sleep 5
  done
done
uptime; echo "mounts=$(grep -c cs-e9560c64 /proc/mounts) efsd=$(pgrep -u $USER -c -x efsd)"; echo SDONE
