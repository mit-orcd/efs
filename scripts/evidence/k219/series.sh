#!/bin/sh
# series.sh RUNDIR [CASES] [TREES]: 10 runs of every case, shape and tree (default "devel k148"), one at a time. Start it in a screen; RUNDIR/out/series.txt
# gets one line a block and DONE. The result lines are in RUNDIR/out/TREE-SHAPE-CASE.log.
R=$1
for case in ${2:-stop control scan hold}; do
  for t in ${3:-devel k148}; do
    for shape in append plain; do
      s=$(date +%s)
      echo "$(sh $R/in/run.sh $R $t $shape 10 1 $case) $(($(date +%s)-s))s" >> $R/out/series.txt
    done
  done
done
echo DONE >> $R/out/series.txt
