#!/bin/bash
# k106-fcstor013-check.sh <dir>: on <dir>/tree, one step at a time: the harnesses that slice the touched client files
# (k106-fcstor013-units.sh in $HOME), the mutants, the touched harnesses under TSan and ASan+UBSan, then `make -i test`
# inside a private network namespace (k106-fcstor013-net.sh in $HOME).
D=$1 H=$HOME
bash $H/k106-fcstor013-units.sh $D
cd $D/tree; export EFS_FUSE_PREFIX=$D/fuse2 LD_LIBRARY_PATH=$D/fuse2/lib TMPDIR=$D/tmp
timeout 900 python3 scripts/evidence/k106/mutants_hello.py . > $D/mutants.log 2>&1; echo "mutants rc=$? killed=$(grep -c ': killed' $D/mutants.log) $(tail -1 $D/mutants.log)"
pass=0 fail=0
for m in EFS_TEST_TSAN EFS_TEST_SANITIZE; do
  for c in $(sed -n 's/^\tpython3 tests\/test_node_waiter_cut.py \([a-z_]*\).*/\1/p' Makefile) k106_commit_cut k171_commit_wait; do
    case $c in k106_commit_cut|k171_commit_wait) t="tests/test_$c.py";; *) t="tests/test_node_waiter_cut.py $c";; esac
    out=$(env $m=1 TSAN_OPTIONS="halt_on_error=1 detect_deadlocks=0" UBSAN_OPTIONS=halt_on_error=1 timeout 200 python3 $t 2>&1 </dev/null); rc=$?
    if [ $rc = 0 ] && ! grep -qE 'Sanitizer|runtime error:' <<<"$out"; then pass=$((pass+1)); else fail=$((fail+1)); echo "FAIL $m $t rc=$rc"; grep -E 'Sanitizer|runtime error|Assert|error:' <<<"$out" | head -5; fi
  done
done
echo "SANITIZERS pass=$pass fail=$fail"
cd $H; MAKEFLAGS=-i bash $H/k106-fcstor013-net.sh $D maketest > $D/maketest.out 2>&1
echo "make -i test commands failed: $(grep -cE '^make(\[[0-9]+\])?: .*Error [0-9]+' $D/maketest.log)"
echo CHECK-DONE
