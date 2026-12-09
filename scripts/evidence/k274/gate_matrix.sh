#!/bin/sh
# gate_matrix.sh SIDE TREE TAG PORTS: cases 1-5 on one side (two runs: the stores of enospc are small). ROUNDS default 100.
set -u
side=$1 tree=$2 tag=$3 ports=$4
d=$(dirname "$0")
PORTS=$ports sh "$d/gate_run.sh" "$side" "$tree" "k274g-$tag-main" efault efault-disjoint append append-mixed threads mounts direct mmap down down-disjoint
K274G_QUOTA=48M PORTS=$ports sh "$d/gate_run.sh" "$side" "$tree" "k274g-$tag-enospc" enospc
echo "MATRIX-DONE $side"
