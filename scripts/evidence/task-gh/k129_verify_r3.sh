#!/bin/bash
# K129 round 3 verification: every command on the final tree, one "rc=N cmd" line each in OUTDIR/verify.txt.
# usage: bash k129_verify_r2.sh TREE OUTDIR   (on the test host; TMPDIR set by the caller)
cd "$1" || exit 2; out=$2; mkdir -p "$out"
run() { local n=$1; shift; "$@" > "$out/$n.out" 2>&1; echo "rc=$? $*" >> "$out/verify.txt"; }
run make-j make -j8
run make-faults-efsd make tests/faults/efsd
run make-test make test
run owner_guard python3 tests/test_append_owner_guard.py
run test_txn ./tests/test_txn
run recipe python3 tests/test_make_test_recipe.py
for i in 1 2 3 4 5; do run gate$i python3 tests/test_k129_idle_appender.py; done
run open_interface ./tests/test_open_interface
run idle_publish python3 tests/test_append_idle_publish.py
run append_tx_k114 ./tests/test_append_transaction k114
run append_tx ./tests/test_append_transaction
run append_receipt ./tests/test_append_receipt
run append_cleanup ./tests/test_append_cleanup
run k42 python3 tests/test_k42_peer_stop_open.py
run tests_for python3 scripts/tests_for.py client/efs_fuse --run
run asan bash tests/sanitizer_check.sh asan
run tsan bash tests/sanitizer_check.sh tsan
echo DONE >> "$out/verify.txt"
