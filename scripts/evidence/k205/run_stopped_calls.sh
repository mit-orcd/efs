#!/bin/sh
# sh run_stopped_calls.sh <built tree> <out dir> <ports lo-hi> <tcp|rdma> <runs>
# forced_prepare.py's utimens() and O_APPEND cases, one six-member cluster at a time: each list-* case once, then
# <runs> rounds of stopped-utimens, stopped-append and both with `second` and `held` (ROUND overrides that list). The tree is built with
# `make all tests/faults/efsd` after `python3 scripts/evidence/k205/trace_forward.py <tree>`. Keeps output and member
# logs under <out dir>/<tag>/, removes the stores (EFS_K205_RM names the tree delete command; ORCD hosts:
# "$HOME/bin/edelete --force --delete"). rdma uses EFS_RDMA_DEV, default mlx5_0. CASES overrides the case list.
# Ends with ALL-DONE and the listener count of the port range.
tree=$1 out=$2 ports=$3 tr=$4 runs=$5
export EFS_TRANSPORT="$tr" EFS_K205_ALL_FORWARD=1 EFS_K205_PORTS="$ports"
[ "$tr" = rdma ] && export EFS_RDMA_DEV="${EFS_RDMA_DEV:-mlx5_0}"
mkdir -p "$out/tmp"
one() {
  tag=$tr-$1-$2${3:+-$3}
  mkdir -p "$out/$tag"
  (cd "$tree" && TMPDIR="$out/tmp" timeout -k 30 300 python3 -u scripts/evidence/k205/forced_prepare.py "$tree" "$1" $3 \
    < /dev/null > "$out/$tag/run.log" 2> "$out/$tag/steps.log")
  echo "RUN $tag rc=$?"
  python3 "$tree/scripts/evidence/k205/stopped_calls_summary.py" "$out/$tag/run.log"
  for w in "$out"/tmp/efs-k205f-*; do
    [ -d "$w" ] || continue
    if grep -q " $w/" /proc/mounts; then echo "MOUNT LEFT $w"; continue; fi
    cp "$w"/c/*.log "$out/$tag/" 2>/dev/null
    ${EFS_K205_RM:-rm -rf} "$w" > /dev/null
  done
}
for c in ${CASES-list-utimens list-append}; do one "$c" 0; done
round="stopped-utimens stopped-append stopped-utimens:second stopped-append:second stopped-utimens:held stopped-append:held"
n=1
while [ "$n" -le "$runs" ]; do
  for v in ${ROUND-$round}; do
    case $v in *:*) one "${v%:*}" "$n" "${v#*:}" ;; *) one "$v" "$n" ;; esac
  done
  n=$((n + 1))
done
# HOLDS, one run each: "<case>/<offset>:<byte>" (forced_prepare.py's EFS_K205_HOLD).
for h in ${HOLDS-}; do
  EFS_K205_HOLD=${h#*/}
  export EFS_K205_HOLD
  one "${h%/*}" "hold$(echo "$EFS_K205_HOLD" | tr : -)"
  unset EFS_K205_HOLD
done
echo "LISTENERS-END $(ss -ltnH | awk '{print $4}' | grep -cE ":($(seq -s '|' "${ports%-*}" "${ports#*-}"))\$")"
echo ALL-DONE
