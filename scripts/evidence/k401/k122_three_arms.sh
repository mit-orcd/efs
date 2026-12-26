#!/bin/bash
# K401: test_k122_same_chunk.py (whole) in three arms in rotation: base, the base built a second time, head.
# Usage: k122_three_arms.sh WORKDIR SRC_REPO [ROUNDS]     WORKDIR on a data slot, empty; the host held alone.
# Needs EFS_FUSE_PREFIX (the private libfuse). Writes one "RUN round arm rc longest" line per run for
# k122_eval.py, and each run's log (every call's duration) as WORKDIR/ARM.ROUND.log.
D=$1; SRC=$2; ROUNDS=${3:-50}
BASE=81e91a0462c099ece48d6f4253b1b2728eca237f; HEAD_SHA=c1c3457ca809fdc3e0306032c0bcdb89117c9471
here=$(cd "$(dirname "$0")" && pwd)
export LD_LIBRARY_PATH=$EFS_FUSE_PREFIX/lib
mkdir -p "$D" || exit 1
for t in base:$BASE base2:$BASE head:$HEAD_SHA; do
  n=${t%:*}
  git clone -q --no-checkout "$SRC" "$D/$n" && git -C "$D/$n" checkout -q "${t#*:}" || exit 1
  (cd "$D/$n" && python3 "$here/record_calls.py" && make -j12 all efsd efs-mgmt efs-fuse tests/faults/efsd > "$D/$n.build" 2>&1) || { echo "$n build failed"; exit 1; }
  echo "$n $(git -C "$D/$n" rev-parse --short=12 HEAD) built $(sha256sum "$D/$n/efs-fuse" | cut -c1-12)"
done
echo "other accounts' builds or daemons: $(ps -e -o user=,comm= | grep -E ' (efsd|efs-fuse|cc1|make|fio)$' | grep -vc "^$USER ")"
echo "own: $(ps -u "$USER" -o comm= | grep -cE '^(efsd|efs-fuse|cc1|fio)$')"
for i in $(seq 1 "$ROUNDS"); do
  case $((i % 3)) in 1) order="base base2 head";; 2) order="base2 head base";; 0) order="head base base2";; esac
  for n in $order; do
    export EFS_STORE_ROOT=$D/$n-store TMPDIR=$D/$n-tmp EFS_MOUNT_ROOT=/tmp/efs/mounts/$(basename "$D")-$n
    mkdir -p "$EFS_STORE_ROOT" "$TMPDIR" "$EFS_MOUNT_ROOT"
    load=$(cut -d' ' -f1 /proc/loadavg)
    (cd "$D/$n" && timeout 900 python3 tests/test_k122_same_chunk.py > "$D/$n.$i.log" 2>&1); rc=$?
    echo "RUN $i $n $rc $(grep -o 'longest call [0-9.]*s' "$D/$n.$i.log" | awk '{sub("s$","",$3); print $3}') load $load"
  done
done
echo "ARMSDONE $(date +%T)"
