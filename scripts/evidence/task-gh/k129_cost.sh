#!/bin/bash
# K129 phase 3: alternate BASE and FIX trees, three runs each, for the two k129_cost.py workloads.
# usage: bash k129_cost.sh BASE_TREE FIX_TREE OUTFILE   (on the test host; TMPDIR set by the caller)
set -u
base=$1; fix=$2; out=$3; here=$(cd "$(dirname "$0")" && pwd)
for w in pause shared; do
  for n in 1 2 3; do
    for side in base fix; do
      t=$base; [ $side = fix ] && t=$fix
      python3 $here/k129_cost.py --tree $t --workload $w --label $side-$n >> $out 2>> $out.err
    done
  done
done
echo DONE >> $out
