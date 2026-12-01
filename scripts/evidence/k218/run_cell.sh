#!/bin/sh
# sh run_cell.sh <built tree> <rates.py> <out dir> <rounds> [cells, default utimens:8; others with ops.py]
# K218: the K205 piece's rate script (scripts/evidence/k205/rates.py, branch claude/k205-utimens-a), cell utimens x8 for
# 30 s on six members, one fresh cluster per round. EFS_K205_PORTS=lo-hi and EFS_TRANSPORT pass through. Each round keeps
# rates.out and the mount and member logs in <out dir>/<round>/; the stores go with EFS_RUN_RM (ORCD hosts:
# "$HOME/bin/edelete --force --delete"). Needs make all tests/faults/efsd (no fault is armed).
tree=$1 rates=$2 out=$3 rounds=$4 cells=${5:-utimens:8}
mkdir -p "$out/tmp"
n=1
while [ "$n" -le "$rounds" ]; do
  mkdir -p "$out/$n"
  TMPDIR="$out/tmp" EFS_K205_KEEP=1 timeout -k 30 600 python3 -u "$rates" "$tree" 30 "$cells" \
    < /dev/null > "$out/$n/rates.out" 2>&1
  echo "RUN $n rc=$? $(grep '^K205 rates' "$out/$n/rates.out")"
  for w in "$out"/tmp/efs-k205r-*; do
    [ -d "$w" ] || continue
    cp "$w"/c/*.log "$out/$n/"
    if grep -q " $w/" /proc/mounts; then echo "MOUNT LEFT $w"
    else ${EFS_RUN_RM:-rm -rf} "$w" > /dev/null; fi
  done
  n=$((n + 1))
done
echo ALL-DONE
