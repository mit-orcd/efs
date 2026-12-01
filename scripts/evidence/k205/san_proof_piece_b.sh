#!/bin/bash
# Usage: san_proof_piece_b.sh <out>, the output directory of a finished run_piece_b_checks.sh. Runs its six Python
# harnesses again in both sanitized trees through a `cc` wrapper that prints, for each program compiled, whether it
# holds the sanitizer's init symbol; then the same for the built binaries.
O=$1
for t in append_cohort append_prepare_batch append_owner_guard append_extent mtime_prepare_batch prepare_wait_progress; do
  echo "$t|tests/test_$t.py"; done > $O/proof.list
for mode in tsan asan; do
  B=$O/san-$mode/build; mkdir -p $O/proof-$mode
  case $mode in tsan) f="-fsanitize=thread -Wno-tsan" ;;
    *) f="-fsanitize=address,undefined -fno-omit-frame-pointer -march=x86-64-v3 -mtune=generic" ;; esac
  cat > $O/proof-$mode/cc <<EOF
#!/bin/sh
/usr/bin/gcc $f "\$@"; rc=\$?
prev=; out=
for a in "\$@"; do [ "\$prev" = -o ] && out=\$a; prev=\$a; done
echo "\${EFS_PROOF_NAME:-} \$(basename "\$out") rc=\$rc tsan=\$(nm "\$out" 2>/dev/null | grep -c __tsan_init) asan=\$(nm "\$out" 2>/dev/null | grep -c __asan_init)" >> $O/proof-$mode.log
exit \$rc
EOF
  chmod 755 $O/proof-$mode/cc; : > $O/proof-$mode.log
  sed 's/^\([a-z_]*\)|/\1|EFS_PROOF_NAME=\1 /' $O/proof.list > $O/proof-$mode.list
  (cd $B && TMPDIR=$O/tmp PATH=$O/proof-$mode:$PATH EFS_TEST_HARNESS_CACHE= EFS_SAN_LIST=$O/proof-$mode.list \
     EFS_SAN_LOGDIR=$O/proof-$mode-run timeout 900 bash tests/sanitizer_check.sh $mode) > $O/proof-$mode-run.log 2>&1
  echo "proof $mode rc=$? $(grep '^VERDICT' $O/proof-$mode-run.log)"
  cat $O/proof-$mode.log
  for b in efsd tests/faults/efsd efs-fuse tests/test_txn tests/test_txn_retire tests/test_meta_apply \
      tests/test_append_transaction tests/test_append_cleanup tests/test_query_catalog; do
    echo "built $mode $b init=$(nm $B/$b 2>/dev/null | grep -c __${mode}_init)"; done
done
echo PROOF-DONE
