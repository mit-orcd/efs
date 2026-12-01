#!/bin/bash
# k96-stop-series.sh: two versions of test_k96_status_slots_live, alternated: "old" is the tree's own test, "new" is
# k96_new.py (first used for the members' stop, then for the setup polling). Not for a gate host. In $K96_W:
# k96-build.sh, k96h.gz (the base tarball to the commit measured, old test), k96_new.py and k96-setup-probe.py. Parts:
# stop-only probe, head (K96_PAIRS pairs, default 20) and unfixed (5 pairs) builds on the idle host, then the head
# beside one whole gate (with the new test) of the same host.
export K96_W=${K96_W:-/tmp/efs-gate-k96s}; cd $K96_W || exit 2
export EFS_FUSE_PREFIX=${EFS_FUSE_PREFIX:-$HOME/efs-deps/libfuse}
ns() { setpriv --pdeathsig KILL unshare -rnmpf --mount-proc --propagation slave --kill-child sh -c 'ip link set lo up && exec "$@"' sh "$@"; }
[ -x unfixed/efs-bench ] || bash k96-build.sh || exit 2
for t in head unfixed; do
    cp $t/tests/test_k96_status_slots_live.py $t/tests/k96_old.py && cp k96_new.py $t/tests/ || exit 2
done
cat > run.sh <<'Q'
# run.sh TREE VERSION NAME: one whole test; its wall time, writers' line and how its members shut down
cd $K96_W/$1 || exit 2
d=$K96_W/tmp/$3; mkdir -p $d; s=$(date +%s.%N)
K96_KEEP=1 TMPDIR=$d timeout 400 python3 -u tests/k96_$2.py > $K96_W/log/$3.log 2>&1; rc=$?
e=$(date +%s.%N)
echo "$3 $(date +%T) rc=$rc wall=$(echo "$e - $s" | bc) $(grep -ho 'failed=[0-9]* busy_workers=[0-9]* max_s=[0-9.]*\|subprocess.TimeoutExpired' $K96_W/log/$3.log | head -1) shutdown: $(grep -ho 'shutdown: outcome=[a-z_-]* rc=-*[0-9]*' $d/efs-k96-*/k96/n*.log | cut -c11- | sort | uniq -c | tr -s ' \n' ' ')gate=$([ -e $K96_W/gate.done ] && echo over || { [ -e $K96_W/gw/gate/start ] && echo running || echo none; })"
$HOME/bin/edelete --force --delete $d > /dev/null
Q
pairs() { # TREE PREFIX N
    for i in $(seq 1 $3); do
        for v in $([ $((i % 2)) = 1 ] && echo old new || echo new old); do ns bash run.sh $1 $v $2-$v-$i; done
    done
}
for part in ${@:-probe head unfixed load}; do
    echo "== $part $(date +%T)"; uptime
    case $part in
    probe)
        i=0
        for v in seq together together seq; do
            i=$((i + 1)); d=$K96_W/tmp/probe-$i; mkdir -p $d
            echo "-- $v"
            TMPDIR=$d ns timeout 300 python3 -u k96-setup-probe.py head 10 $v > log/probe-$i-$v.log 2>&1
            echo "rc=$?"; sed -n '/^--- 10 runs/,$p' log/probe-$i-$v.log | grep -v efs-mgmt
        done ;;
    head) pairs head head ${K96_PAIRS:-20} ;;
    unfixed) pairs unfixed unfixed 5 ;;
    load)
        rm -f gate.done gw/gate/start
        mkdir -p g gw && tar -xzf $HOME/efs-base-6ede10a1e.tar.gz -C g || exit 2
        (cd g && zcat ../k96h.gz | git apply --binary -p1) > log/apply-g.log 2>&1 || { echo apply-failed; exit 2; }
        cp k96_new.py g/tests/test_k96_status_slots_live.py
        ( bash g/scripts/evidence/gate-budget/gate-sampled.sh $K96_W/gw $K96_W/g > gate.out 2>&1; echo "gate rc=$?" >> gate.out; touch gate.done ) &
        until [ -e gw/gate/start ] || [ -e gate.done ]; do read -t 5 <> <(:); done
        echo gate-started $(date +%T)
        i=0
        while [ ! -e gate.done ]; do
            i=$((i + 1))
            for v in $([ $((i % 2)) = 1 ] && echo old new || echo new old); do ns bash run.sh head $v load-$v-$i; done
        done
        wait; cat gate.out; head -3 gw/gate/summary.txt; grep k96 gw/gate/timings.tsv ;;
    esac
done
echo SERIES-DONE $(date +%T)
