#!/bin/sh
# sh run_open_after_abort.sh <built tree> <out dir> <rounds> <ports lo-hi>
# open_after_abort.py's two cases over TCP and RDMA, <rounds> times, one six-member cluster at a time. Keeps output,
# logs and stacks under <out dir>/<tag>/ and removes the stores (EFS_HALT_RM names the tree delete command; ORCD hosts:
# "$HOME/bin/edelete --force --delete"). rdma uses EFS_RDMA_DEV, default mlx5_0.
tree=$1 out=$2 rounds=$3 ports=$4
export EFS_K205_PORTS="$ports" EFS_RDMA_DEV="${EFS_RDMA_DEV:-mlx5_0}"
mkdir -p "$out/tmp"
n=1
while [ "$n" -le "$rounds" ]; do
  for t in tcp rdma; do
    for c in after-abort-write after-abort-truncate; do
      tag=$t-$c-$n
      mkdir -p "$out/$tag"
      (cd "$tree" && TMPDIR="$out/tmp" EFS_TRANSPORT=$t timeout -k 30 300 python3 -u \
        scripts/evidence/halted-member/open_after_abort.py "$tree" "$c" < /dev/null > "$out/$tag/run.log" 2> "$out/$tag/steps.log")
      echo "RUN $tag rc=$? $(grep '^OPEN ' "$out/$tag/run.log" | cut -c1-200)"
      for w in "$out"/tmp/efs-k205f-*; do
        [ -d "$w" ] || continue
        if grep -q " $w/" /proc/mounts; then echo "MOUNT LEFT $w"; continue; fi
        cp "$w"/c/*.log "$out/$tag/" 2>/dev/null
        ${EFS_HALT_RM:-rm -rf} "$w" > /dev/null
      done
    done
  done
  n=$((n + 1))
done
echo "LISTENERS-END $(ss -ltnH | awk '{print $4}' | grep -cE ":($(seq -s '|' "${ports%-*}" "${ports#*-}"))\$")"
echo ALL-DONE
