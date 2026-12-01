#!/bin/bash
# k106-fcstor013-rb.sh <branch dir> <devel dir>: the loads on the branch, then the 5.5 s and 8 s rebuild runs, branch
# and devel alternating, both with the branch's drivers copied into the devel tree. One test at a time.
B=$1 V=$2
./k106-fcstor013-live.sh $B live-count final-load > $B/live-count.out 2>&1
for r in $(seq 1 15); do for t in $B $V; do ./k106-fcstor013-live.sh $t rb5.5-r$r rebuild1 2>&1 | grep -A3 '^rc=' | sed "s|^|$(basename $t) r$r |"; done; done
for r in 1 2 3; do for t in $B $V; do ./k106-fcstor013-live.sh $t rb8-r$r rebuild8 2>&1 | grep -A3 '^rc=' | sed "s|^|$(basename $t) r$r |"; done; done
echo RB-DONE
