#!/bin/bash
# k106-fcstor013-units.sh <dir>: on the built <dir>/tree, the waiter-cut cases of the Makefile and the harnesses that
# slice node_cache.c, write.c or data_commit.c.
D=$1; export EFS_FUSE_PREFIX=$D/fuse2 LD_LIBRARY_PATH=$D/fuse2/lib TMPDIR=$D/tmp; mkdir -p $TMPDIR; cd $D/tree
pass=0 fail=0
run() { local s=$(date +%s) out; out=$(timeout -k 10 300 "$@" 2>&1 </dev/null); local rc=$?
  if [ $rc = 0 ]; then pass=$((pass+1)); else fail=$((fail+1)); echo "FAIL rc=$rc $(( $(date +%s)-s ))s $*"; echo "$out" | grep -E 'error|Assert|assert|FAIL' | head -6 | cut -c1-300; fi; }
make -j24 tests/test_data_commit tests/test_data_commit_index tests/test_member_view > $D/unit-build.log 2>&1 || { echo UNIT-BUILD-FAIL; grep -m8 error $D/unit-build.log; }
for c in $(sed -n 's/^\tpython3 tests\/test_node_waiter_cut.py \([a-z_]*\).*/\1/p' Makefile); do run python3 tests/test_node_waiter_cut.py $c; done
for t in k171_commit_wait conn_checkout_budget node_reprobe node_probe_exchange k106_commit_cut resolver_deadline put_reply_deadline k176_full_ask put_drain address_parser declaration_gate_handler put_retry_budget; do run python3 tests/test_$t.py; done
for t in data_commit data_commit_index member_view; do run ./tests/test_$t; done
echo "UNITS pass=$pass fail=$fail"
