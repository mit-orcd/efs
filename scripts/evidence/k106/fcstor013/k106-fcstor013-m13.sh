#!/bin/bash
# k106-fcstor013-m13.sh <dir> [hold seconds]: scripts/evidence/k106/mounts13.py on <dir>/tree, 13 mounts.
D=$1; mkdir -p $D/tmp; cd $D/tree; date -u; uptime
env EFS_FUSE_PREFIX=$D/fuse2 LD_LIBRARY_PATH=$D/fuse2/lib EFS_EVIDENCE_PORTS=20000-20099 TMPDIR=$D/tmp K106_KEEP=1 K106_HOLD=${2:-600} \
  timeout -k 30 900 python3 -u scripts/evidence/k106/mounts13.py; rc=$?
echo "listeners left: $(ss -ltnH | awk '{print $4}' | grep -cE ':200[0-9][0-9]$') processes left: $(pgrep -u $USER -cf $D/tree)"
date -u; uptime; exit $rc
