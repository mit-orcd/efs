#!/bin/bash
# K234: the throttled cell. <tree> is a built tree whose `efsd` is a script that runs efsd.real under `taskset -c 0`:
#   printf '#!/bin/sh\nexec taskset -c 0 "$(dirname "$0")/efsd.real" "$@"\n' > efsd   (after mv efsd efsd.real; chmod +x)
# `burners` busy loops are pinned to the same CPU 0 for the duration of the case, so the three members share one CPU
# with them: one REPORT of 768 records then takes 11 to 16 s on intel2 (4 burners; 2 gave 7.5 s).
# usage: throttle.sh <tree> <label> <burners> <files>     (K190's driver stops efs-fuse with SIGTERM, files open)
D=$HOME/efs-facts-k234; cd $D; . ./env.sh; ulimit -n 16384; mkdir -p thr
pids=(); for i in $(seq 1 $3); do taskset -c 0 sh -c "while :; do :; done" & pids+=($!); done
(cd $1; K190_ONE_WRITE=1 K190_LOGS=$D/thr/$2 timeout 600 python3 scripts/evidence/k190/many_files.py stop:$4 > $D/thr/$2.out 2>&1; echo "EXIT $?" >> $D/thr/$2.out)
kill ${pids[@]} 2>/dev/null; wait 2>/dev/null
