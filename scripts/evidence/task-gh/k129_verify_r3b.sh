#!/bin/bash
# K129 round 3 review commit: one "rc=N cmd" line each in OUTDIR/verify.txt, then the "fence ignores guards" mutant.
# usage: bash k129_verify_r3b.sh TREE OUTDIR   (on the test host; TMPDIR set by the caller)
cd "$1" || exit 2; out=$2; mkdir -p "$out"
run() { local n=$1; shift; "$@" > "$out/$n.out" 2>&1; echo "rc=$? $*" >> "$out/verify.txt"; }
run make-j make -j8
run test-bins make test-bins
run make-test make test
run test_txn ./tests/test_txn
run append_tx_k114 ./tests/test_append_transaction k114
run append_tx ./tests/test_append_transaction
run append_cleanup ./tests/test_append_cleanup
run append_receipt ./tests/test_append_receipt
run session ./tests/test_session
run fence_guard ./tests/test_session_fence_guard
run owner_guard python3 tests/test_append_owner_guard.py
run recipe python3 tests/test_make_test_recipe.py
python3 scripts/evidence/task-gh/k129_mutants_r3.py "$1" "$1/../mut" "$out/mutants.txt" > "$out/mutants.log" 2>&1
echo DONE >> "$out/verify.txt"
