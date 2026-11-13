#!/bin/bash
# K132 verification: one "rc=N cmd" line each in OUTDIR/verify.txt, then the mutants.
# usage: bash k132_verify.sh TREE OUTDIR   (on the test host; TMPDIR set by the caller)
cd "$1" || exit 2; out=$2; mkdir -p "$out"
run() { local n=$1; shift; "$@" > "$out/$n.out" 2>&1; echo "rc=$? $*" >> "$out/verify.txt"; }
run make-j make -j8
run test-bins make test-bins
run make-test make test
run recipe python3 tests/test_make_test_recipe.py
run test_txn ./tests/test_txn
run fence_guard ./tests/test_session_fence_guard
run append_tx_k114 ./tests/test_append_transaction k114
run append_tx ./tests/test_append_transaction
run append_cleanup ./tests/test_append_cleanup
run append_receipt ./tests/test_append_receipt
run session ./tests/test_session
run owner_guard python3 tests/test_append_owner_guard.py
for i in 1 2 3; do run gate$i python3 tests/test_k129_idle_appender.py; done
run k42 python3 tests/test_k42_peer_stop_open.py
run cohort python3 tests/test_append_cohort.py
run tests_for python3 scripts/tests_for.py server/raft_host --run
run tests_for_txn python3 scripts/tests_for.py meta/txn --run
run asan bash tests/sanitizer_check.sh asan
run tsan bash tests/sanitizer_check.sh tsan
mkdir -p "$1/../mut"
python3 scripts/evidence/task-gh/k132_mutants.py "$1" "$1/../mut" "$out/mutants.txt" > "$out/mutants.log" 2>&1
echo DONE >> "$out/verify.txt"
