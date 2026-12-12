#!/bin/bash
# N alternating pairs (old, new, old, new...) of run.py on one host.
# Usage, from a built or unpacked tree of the harness: series.sh OLD_ID NEW_ID N OUTDIR [NAME]
# Paths default to /data1/efs/{bin,runs,mounts,logs}; override with BIN_ROOT, RUN_ROOT, MOUNT_ROOT, LOG_ROOT.
# Binaries: BIN_ROOT/<id>/ (scripts/efs-build.sh). Run directories RUN_ROOT/NAME-<tag> and MOUNT_ROOT/NAME-<tag> are
# removed after each run; logs go to LOG_ROOT/<id>/NAME-<tag>/, the summary lines to OUTDIR/results.
# DRIVES="02 03 ... 13" (fcstor): one /data1/NN per store; then RUN_ROOT is unused.
set -u
old=$1 new=$2 n=$3 out=$4 name=${5:-owp}
here=$(cd "$(dirname "$0")" && pwd)
bins=${BIN_ROOT:-/data1/efs/bin} runs=${RUN_ROOT:-/data1/efs/runs} mounts=${MOUNT_ROOT:-/data1/efs/mounts}
logs=${LOG_ROOT:-/data1/efs/logs} drives=${DRIVES:-}
mkdir -p "$out"
for i in $(seq "$n"); do
  for arm in old new; do
    id=$old; [ $arm = new ] && id=$new
    tag=$arm-$i run=$name-$arm-$i
    store=$runs/$run dirs= list=
    for d in $drives; do
      dirs="$dirs /data1/$d/$run" list="$list${list:+,}/data1/$d/$run"
    done
    [ -z "$drives" ] || store=${list%%,*}
    mkdir -p "$store" $dirs "$mounts/$run"
    echo "$tag load=$(cut -d' ' -f1-3 /proc/loadavg) avail_kb=$(df --output=avail "$store" | tail -1 | tr -d ' ')" >> "$out/results"
    EFS_STORE_ROOT=$store TMPDIR=$mounts/$run EFS_TRANSPORT=tcp OWP_DRIVES=$list \
      EFS_LOG_OUT=$logs/$id/$run \
      timeout -k 10 600 python3 "$here/../k185/gate_ports.py" "$here/run.py" "$tag" "$bins/$id" > "$out/$tag.full" 2>&1
    rc=$?
    { grep '^RESULT' "$out/$tag.full"; echo "$tag EXIT $rc"; } >> "$out/results"
    for d in "$store" $dirs "$mounts/$run"; do
      [ ! -d "$d" ] || "$HOME/bin/edelete" --force --delete "$d" >/dev/null 2>&1
    done
    sync
    sleep 10
  done
done
echo SERIES_DONE >> "$out/results"
