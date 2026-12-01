#!/bin/bash
# one whole gate of tree g (this branch) and beside it the old and new K96 test alternated; then the new test on the unfixed build
W=/tmp/efs-gate-k96; cd $W || exit 2
mkdir -p g gw && tar -xzf $HOME/efs-base-6ede10a1e.tar.gz -C g || exit 2
(cd g && zcat ../k96g.gz | git apply --binary -p1) > log/apply-g.log 2>&1 || { echo apply-failed; exit 2; }
cp head/tests/test_k96_status_slots_live.py head/tests/k96_old.py
cp g/tests/test_k96_status_slots_live.py head/tests/k96_new.py
cp g/tests/test_k96_status_slots_live.py unfixed/tests/k96_new.py
( bash g/scripts/evidence/gate-budget/gate-sampled.sh $W/gw $W/g > gate.out 2>&1; echo "gate rc=$?" >> gate.out; touch gate.done ) &
until [ -e gw/gate/start ] || [ -e gate.done ]; do read -t 5 <> <(:); done
echo gate-started; uptime
cat > ab.sh <<'Q'
W=/tmp/efs-gate-k96; cd $W
run() { # tree test name
    mkdir -p tmp/$3; s=$(date +%s.%N)
    (cd $1 && TMPDIR=$W/tmp/$3 timeout 400 python3 -u tests/$2) > log/$3.log 2>&1; rc=$?
    echo "$3 rc=$rc wall=$(echo "$(date +%s.%N) - $s" | bc) $(grep -o 'failed=[0-9]* busy_workers=[0-9]* max_s=[0-9.]*' log/$3.log) gate=$([ -e $W/gate.done ] && echo over || echo running)"
    [ $rc = 0 ] && $HOME/bin/edelete --force --delete $W/tmp/$3 > /dev/null
}
if [ "$1" = ab ]; then
    i=0
    while [ ! -e gate.done ]; do
        i=$((i+1))
        if [ $((i % 2)) = 1 ]; then o="old new"; else o="new old"; fi
        for v in $o; do run head k96_$v.py ab-$v-$i; done
    done
else
    for i in 1 2 3; do run unfixed k96_new.py unfixed-new-$i; done
fi
Q
setpriv --pdeathsig KILL unshare -rnmpf --mount-proc --propagation slave --kill-child sh -c 'ip link set lo up && exec bash ab.sh ab'
echo AB-DONE; uptime
setpriv --pdeathsig KILL unshare -rnmpf --mount-proc --propagation slave --kill-child sh -c 'ip link set lo up && exec bash ab.sh unfixed'
echo LOAD-DONE
