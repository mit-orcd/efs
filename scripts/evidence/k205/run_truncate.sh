#!/bin/sh
# sh run_truncate.sh <built tree> <out dir> <ports lo-hi> <runs> "<group>:<transfer|stop> ..."
# Runs truncate_change.py once per placement, one cluster at a time; keeps output and logs under <out dir>/<tag>/ and
# removes the stores.
# EFS_K205_RM names the tree delete command (ORCD hosts: "$HOME/bin/edelete --force --delete"). Ends with ALL-DONE and the listener count of 18400-18799.
tree=$1 out=$2 ports=$3 runs=$4 places=$5
mkdir -p "$out/tmp"
for p in $places; do
  tag=trunc-$(echo "$p" | tr : -)
  mkdir -p "$out/$tag"
  (cd "$tree" && TMPDIR="$out/tmp" EFS_K205_PORTS=$ports timeout -k 30 1500 python3 -u \
    scripts/evidence/k205/truncate_change.py "$tree" $(echo "$p" | tr : ' ') "$runs" < /dev/null > "$out/$tag/run.log" 2>&1)
  echo "RUN $tag rc=$? $(grep '^K204 summary' "$out/$tag/run.log")"
  for w in "$out"/tmp/efs-k204t-*; do
    [ -d "$w" ] || continue
    if grep -q " $w/" /proc/mounts; then echo "MOUNT LEFT $w"; continue; fi
    cp "$w"/s/*.log "$out/$tag/" 2>/dev/null
    ${EFS_K205_RM:-rm -rf} "$w" > /dev/null
  done
done
echo "LISTENERS-END $(ss -ltnH | awk '{print $4}' | grep -cE ":(18[4-7][0-9][0-9])\$")"
echo ALL-DONE
