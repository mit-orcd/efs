#!/bin/sh
# sh run_halted.sh <built tree> <out dir> <rounds> "<transport>:<members>:<N|I|O|D> ..." [call ...]
# Runs halted_calls.py once per cell and round, one cluster at a time, in <out dir>/<tag>/. EFS_EVIDENCE_PORTS=lo-hi is
# required; EFS_RDMA_DEV passes through. Naming calls tags a run as a solo control unless EFS_HALT_TAG names it. A run's stores are removed with EFS_HALT_RM (ORCD hosts:
# "$HOME/bin/edelete --force --delete") unless a call returned wrong bytes or names, when they are kept and named.
tree=$1 out=$2 rounds=$3 cells=$4
shift 4
mkdir -p "$out/tmp"
n=1
while [ "$n" -le "$rounds" ]; do
  for cell in $cells; do
    t=${cell%%:*} rest=${cell#*:}
    m=${rest%:*} cond=${rest#*:}
    tag=$t-$m-$cond-$n
    if [ -n "$EFS_HALT_TAG" ]; then tag=$tag-$EFS_HALT_TAG
    elif [ $# -gt 0 ]; then tag=$tag-solo-$(echo "$*" | tr ' ' -); fi
    (cd "$tree" && TMPDIR="$out/tmp" EFS_TRANSPORT=$t EFS_EVIDENCE_REUSE=1 timeout -k 30 900 python3 -u \
      scripts/evidence/halted-member/halted_calls.py "$tree" "$m" "$cond" "$out/$tag" "$@" < /dev/null > "$out/$tag.out" 2>&1)
    echo "RUN $tag rc=$? $(tail -1 "$out/$tag.out" | cut -c1-300)"
    wrong=$(python3 -c 'import json,sys
r = json.load(open(sys.argv[1]))
print(sum(1 for c in r["calls"] for q in c.get("parts", []) if not q["errno"] and not q["ok"]))' "$out/$tag/result.json" 2>/dev/null)
    for w in "$out"/tmp/efs-halt-*; do
      [ -d "$w" ] || continue
      if grep -q " $w/" /proc/mounts; then echo "MOUNT LEFT $w"
      elif [ "${wrong:-0}" != 0 ]; then echo "WRONG BYTES OR NAMES, stores kept: $w"; mv "$w" "$out/$tag/stores"
      else ${EFS_HALT_RM:-rm -rf} "$w" > /dev/null; fi
    done
  done
  n=$((n + 1))
done
echo "LISTENERS-END $(ss -ltnH | awk '{print $4}' | grep -cE ":(194[0-9][0-9])\$")"
echo ALL-DONE
