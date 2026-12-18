#!/bin/bash
# Run one lane-2 cell on ORCD hosts from the Mac, after `checkout.sh` holds for every host named and a build exists on them.
#   run_cell.sh CELL(k12|k20g|k20f|k14|k35|k37|k39|k41) tcp|rdma N OUTDIR [BIN_ID SRC_ID]     (BIN_ID/SRC_ID: build dir names, default $EFS_CELLS_BUILD)
# Members fcstor007..fcstor011 unless EFS_CELLS_MEMBERS names held hosts (k35/k37/k12/k14 take the first three), client fcstor003. Raw output goes to OUTDIR (outside Git).
set -eo pipefail
cell=$1 tr=$2 n=$3 out=$4; id=${5:-${EFS_CELLS_BUILD:?set EFS_CELLS_BUILD to the <commit>-<tag> build name}}
here=$(cd "$(dirname "$0")/.." && pwd)
B=/tmp/efs/bin/$id T=/home/erbmi1/efs/src/$id
if [ "$tr" = rdma ]; then net=172.16.223; extra=(--transport rdma --rdma-dev mlx5_2); else net=10.1.223; extra=(); fi
m=()
if [ -n "${EFS_CELLS_MEMBERS:-}" ]; then   # held member hosts, in order (e.g. "fcstor007 fcstor009 fcstor010"); address = last octet + 54
  for h in $EFS_CELLS_MEMBERS; do m+=(--member "$h=$net.$((10#${h#fcstor} + 54))"); done
else
  for k in 1 2 3 4 5; do m+=(--member "$(printf fcstor%03d $((6 + k)))=$net.$((60 + k))"); done
fi
args=(--ssh "$here/cells_lib/onhost_ssh.sh" --src "$T" --bin "$B" --run "cells-$cell-$tr-$n" --out "$out/$cell-$tr-$n" --client fcstor003 "${extra[@]}")
m6=("${m[@]}" --member "fcstor006=$net.60")   # k41's sixth member (fcstor014/015 were down)
case $cell in
  k41) exec python3 "$here/k41/distinct_hosts.py" "${args[@]}" --efsd "${EFS_FAULTS_EFSD:-$T/tests/faults/efsd}" "${m6[@]}" ;;
  k37) exec python3 "$here/k37/distinct_hosts.py" "${args[@]}" --efsd "${EFS_FAULTS_EFSD:-$T/tests/faults/efsd}" "${m[@]:0:6}" ;;
  k35) exec python3 "$here/k35/distinct_hosts.py" "${args[@]}" --efsd "${EFS_FAULTS_EFSD:-$T/tests/faults/efsd}" "${m[@]:0:6}" ;;
  k14) exec python3 "$here/k14/distinct_hosts.py" "${args[@]}" --client-b fcstor006 "${m[@]:0:6}" ;;
  k20g) exec python3 "$here/k20/distinct_hosts.py" --phase grow "${args[@]}" "${m[@]}" ;;
  k20f) exec python3 "$here/k20/distinct_hosts.py" --phase full "${args[@]}" "${m[@]:0:8}" ;;
  k12) exec python3 "$here/k12/distinct_hosts.py" --faults-src "${T}-faults" "${args[@]}" "${m[@]:0:6}" ;;
  k39) exec python3 "$here/k39/distinct_hosts.py" "${args[@]}" "${m[@]}" ;;
  *) echo "unknown cell $cell" >&2; exit 2 ;;
esac
