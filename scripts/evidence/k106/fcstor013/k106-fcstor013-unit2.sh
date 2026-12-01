#!/bin/bash
# k106-fcstor013-unit2.sh <dir>: the node_cache unit tests and the K106 mutants on <dir>/tree.
D=$1; export EFS_FUSE_PREFIX=$D/fuse2 LD_LIBRARY_PATH=$D/fuse2/lib TMPDIR=$D/tmp; mkdir -p $TMPDIR; cd $D/tree
fail=0
for c in halted slow two noreply deadline race ticket_halted ticket_slow drop_one dial_marks dial_all_threads dial_refused dial_late dial_deadline dial_cut dial_marked dial_first dial_answered dial_answered_silent rdma; do
  timeout 200 python3 tests/test_node_waiter_cut.py $c > $D/unit.out 2>&1; rc=$?; echo "rc=$rc waiter_cut $c"; [ $rc = 0 ] || { fail=1; tail -3 $D/unit.out; }
done
for t in node_probe_exchange node_reprobe conn_checkout_budget put_drain address_parser declaration_gate_handler resolver_deadline put_retry_budget k35_placement; do
  [ -f tests/test_$t.py ] || { echo "NOFILE $t"; continue; }
  timeout 300 python3 tests/test_$t.py > $D/unit.out 2>&1; rc=$?; echo "rc=$rc $t"; [ $rc = 0 ] || { fail=1; tail -3 $D/unit.out; }
done
{ make tests/test_member_view tests/test_declaration_gate > $D/unit.out 2>&1 && timeout 300 ./tests/test_member_view >> $D/unit.out 2>&1; }; rc=$?; echo "rc=$rc member_view"; [ $rc = 0 ] || { fail=1; tail -3 $D/unit.out; }
timeout 1500 python3 scripts/evidence/k106/mutants_hello.py $D/tree || fail=1
echo "UNITS fail=$fail"; exit $fail
