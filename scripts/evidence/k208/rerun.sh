#!/bin/bash
# The Nov 30 K208 rerun's runner (page section 43). On the test host, with one built tree per side under ~/efs-k171/
# and K209's order.py at ~/efs-k171/order.py:   rerun.sh build|facts|load|test|stress <tree> [tag | from to]
#   facts <tree> <tag>        the burst cell, two cells of 60 s
#   load <tree> <from> <to>   that many runs of the K208 test, six at a time
#   test <tree> <from> <to>   the same runs one after another
#   stress <tree> <tag>       stuck_resolve.py 150 16, shrinks every 0.3 s (start both trees at once for a pair)
# Every call ends within 300 s. Every cluster is counted by census_run.py. Diagnosis runs set
# K209_ORDER=census_split.py's path, K209_ORDER_BASE=order.py's path, K209_KEEP and K208_LOGS.
T=$HOME/efs-k171/$2; cd $T || exit 1
export TMPDIR=$HOME/efs-k171/tmp K209_ORDER=${K209_ORDER:-$HOME/efs-k171/order.py}; L=${K208_LOGS:-$HOME/efs-k171/logs-k208r}; mkdir -p $L $TMPDIR
C=scripts/evidence/k208/census_run.py; K=tests/test_k208_shrink_beside_fsync.py
case $1 in
build) s=$SECONDS; timeout -k 10 280 make -j16 tests/faults/efsd efs-fuse efs-mgmt tests/faults/fullwait-client > $L/build-$2.log 2>&1; echo "build $2 rc=$? $((SECONDS-s))s warnings=$(grep -c warning: $L/build-$2.log)"; sha256sum src/client/write.c efs-fuse tests/faults/efsd $K $C ;;
facts) s=$SECONDS; EFS_EVIDENCE_PORTS=19000-19199 timeout -k 10 290 python3 -u $C scripts/evidence/k185/gate_ports.py scripts/evidence/facts/truncate_beside.py --seconds 60 --cells multi:other:20:burst,multi:other:20:burst < /dev/null > $L/facts-$2-$3.log 2>&1; echo "facts $2 $3 rc=$? $((SECONDS-s))s" ;;
load) s=$SECONDS; seq $3 $4 | timeout -k 10 290 xargs -P6 -I{} sh -c 'timeout -k 5 200 python3 -u '"$C $K"' > '"$L/load-$2"'-{}.log 2>&1; echo "run {} rc=$?"'; echo "load $2 $3..$4 $((SECONDS-s))s" ;;
test) for i in $(seq $3 $4); do s=$SECONDS; timeout -k 10 140 python3 -u $C $K > $L/solo-$2-$i.log 2>&1; echo "solo $2 run $i rc=$? $((SECONDS-s))s"; done ;;
stress) s=$SECONDS; K208_GAP_S=0.3 timeout -k 10 285 python3 -u $C scripts/evidence/k208/stuck_resolve.py 150 16 < /dev/null > $L/stress-$2-$3.log 2>&1; echo "stress $2 $3 rc=$? $((SECONDS-s))s"; grep -E '^ran|^  |K209-census|logs kept' $L/stress-$2-$3.log | cut -c1-260 ;;
esac
echo "mounts=$(grep -c efs-k171 /proc/mounts) procs=$(pgrep -u maik -c 'efsd|efs-fuse')"; df -h / | tail -1 | awk '{print "free", $4}'
