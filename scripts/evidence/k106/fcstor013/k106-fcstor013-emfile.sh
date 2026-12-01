#!/bin/bash
# k106-fcstor013-emfile.sh <root> <log name> <tree name>... then lines on stdin: "<repeat> VAR=value ..."
# Each line runs scripts/evidence/k106/emfile.py in every named tree under <root> in turn, <repeat> times, so the
# trees alternate. <root>/after/fuse2 is the libfuse prefix of k106-fcstor013-b.sh. Output appends to <root>/<log name>.
D=$1 LOG=$1/$2; shift 2
trees=("$@")
export LD_LIBRARY_PATH=$D/after/fuse2/lib EFS_EVIDENCE_PORTS=20000-20099 EFS_EVIDENCE_REUSE=1
mkdir -p "$D/tmp"
while read -r n vars; do
  for i in $(seq "$n"); do
    for t in "${trees[@]}"; do
      echo "=== $(date +%T) tree=$t run=$i $vars" >> "$LOG"
      (cd "$D/$t/tree" && env TMPDIR="$D/tmp" $vars timeout -s INT -k 60 900 python3 scripts/evidence/k106/emfile.py) >> "$LOG" 2>&1 < /dev/null
      echo "rc=$?" >> "$LOG"
    done
  done
done
echo ALL-DONE >> "$LOG"
