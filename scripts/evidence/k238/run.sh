#!/bin/bash
# K238: one run on a fresh four-member cluster. run.sh LABEL base|probe|lean|fix|defer|fixdefer both|neither     (run on the Mac)
# Prerequisites on the ORCD side: $HOME/efs-k238/{base,probe,lean} built (probe = base copy + probe.py; lean = base copy + probe.py --lean; fix: --only-lean; defer: --no-probe --defer; fixdefer: --only-lean --defer), shared home.
# both: node 2 (the member REPORTs reach) leads groups 0 and 2. neither: node 1 leads group 0, node 3 leads group 2.
# Raw output: $HOME/efs-k238/out/LABEL. Stores: /data1/02/efs-k238-$USER on each member.
set -euo pipefail
label=$1 build=$2 place=$3
O=${ORCD:-/Users/mike/git/efs/.claude/coord-scripts/orcd}
here=$(cd "$(dirname "$0")" && pwd)
nodes=(fcstor003 fcstor004 fcstor005 fcstor006) client=${CLIENT:-fcstor011}
r() { $O "$1" "bash -s -- ${*:2}" < "$here/host.sh" 2> >(grep -v bashrc >&2); }
for h in "${nodes[@]}" $client; do r $h stop; done
seed=$(r ${nodes[0]} start $build $label 1 -)
for i in 2 3 4; do r ${nodes[$((i-1))]} start $build $label $i $seed >/dev/null; done
r $client mount $build $label $seed $place
for h in "${nodes[@]}" $client; do r $h stop $label; done
