#!/bin/sh
# gate.sh RUNDIR [TREE]: host checks of the K219 fix, after build.sh made RUNDIR/TREE (default fix): make test, ASan and
# TSan runs of the three harnesses the change touches, test_txn_stack_frames and the mounted append commands, each in a
# private network namespace (no IB devices). One line a command in RUNDIR/out/gate.txt, then DONE; logs beside it.
R=$1; . $R/env; cd $R/${2:-fix} || exit 1; O=$R/out/gate.txt
u=$(id -u); g=$(id -g)
ns() { unshare -rnm sh -c 'ip link set lo up && mount -t tmpfs none /dev/infiniband && exec "$@"' sh "$@"; }
own() { unshare -rn sh -c 'ip link set lo up && u=$1 g=$2 && shift 2 && exec unshare --map-user=$u --map-group=$g -- "$@"' sh $u $g "$@"; }
run() { n=$1; w=$2; shift 2; s=$(date +%s); $w timeout -k 30 900 sh -c "$*" > $R/out/gate-$n.log 2>&1; rc=$?; echo "$n rc=$rc $(($(date +%s)-s))s $*" >> $O; }
run make-test ns make -j16 test
for t in test_append_prepare_batch test_append_extent test_k191_close_step; do
  run asan-$t own "CC='gcc -g -fsanitize=address,undefined -fno-sanitize-recover=all' python3 tests/$t.py"
  run tsan-$t own "CC='gcc -g -fsanitize=thread' python3 tests/$t.py"
done
run stack-frames own python3 tests/test_txn_stack_frames.py
i=0
while read -r line; do i=$((i+1)); run m$i ns "$line"; done <<'EOF'
python3 tests/test_k148_dead_coordinator.py
python3 tests/test_k191_late_reserve.py
python3 tests/test_k191_failed_append.py
python3 tests/test_k171_halted_leader_abandon.py
python3 tests/test_k171_idle_kick.py
python3 tests/test_k129_idle_appender.py
python3 tests/test_k129_dead_appender.py
python3 tests/test_k137_shared_append.py
python3 tests/test_k137_foreign_hold.py
python3 tests/test_k142_ordered_wait.py
python3 tests/test_k114_false_cut.py append
python3 tests/test_k211_append_beside.py
python3 tests/test_k122_late_report.py
python3 tests/test_k122_late_report.py two
python3 tests/test_k188_held_append.py rewrite
python3 tests/test_k188_held_append.py cut
python3 tests/test_k188_held_append.py open closed stale-cut lost relen held
python3 tests/test_report_stepdown.py
./tests/test_append_transaction
python3 tests/test_append_sequence.py
EOF
echo DONE >> $O
