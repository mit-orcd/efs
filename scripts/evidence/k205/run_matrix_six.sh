#!/bin/sh
# sh run_matrix_six.sh <built tree> <out dir> <ports lo-hi> <rounds> "<lead0>:<lead2>:<stop> ..."
# Runs six_write.py once per placement per round, one cluster at a time; keeps each run's output and member and
# mount logs under <out dir>/<tag>/ and removes the run's stores
# (EFS_K205_RM names the tree delete command; ORCD hosts: "$HOME/bin/edelete --force --delete"). Ends with ALL-DONE and the listener count.
tree=$1 out=$2 ports=$3 rounds=$4 places=$5
here=$(dirname "$(readlink -f "$0")") # before any cd: $0 may be relative
mkdir -p "$out/tmp"
n=1
while [ "$n" -le "$rounds" ]; do
  for p in $places; do
    tag=stall-$(echo "$p" | tr : -)-$n
    mkdir -p "$out/$tag"
    (cd "$tree" && TMPDIR="$out/tmp" EFS_K205_PORTS=$ports timeout -k 30 400 python3 -u \
      "$here/six_write.py" "$tree" $(echo "$p" | tr : ' ') < /dev/null > "$out/$tag/run.log" 2>&1)
    echo "RUN $tag rc=$? $(grep -oE '"verdict": "[A-Z]+", "bad": \[[^]]*\]' "$out/$tag/run.log")"
    for w in "$out"/tmp/efs-k205s-*; do
      [ -d "$w" ] || continue
      if grep -q " $w/" /proc/mounts; then echo "MOUNT LEFT $w"; continue; fi
      cp "$w"/s/*.log "$out/$tag/" 2>/dev/null
      ${EFS_K205_RM:-rm -rf} "$w" > /dev/null
    done
  done
  n=$((n + 1))
done
echo "LISTENERS-END $(ss -ltnH | awk '{print $4}' | grep -cE ":(18[4-7][0-9][0-9])\$")"
echo ALL-DONE
