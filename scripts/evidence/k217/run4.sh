# K217 in-flight case (fcstor004): 2b541483d on devel 448c7ee80. Mounted tests, unit harnesses, sanitizers. Prerequisites:
# a base archive $HOME/efs-base-6ede10a1e.tar.gz and, in $R, fix.diff.gz (gzipped
# `git diff --binary 6ede10a1e 2b541483d -- . ':!graphify-out'`). libfuse 3.12 or newer under $HOME/efs-deps/libfuse.
# Ports 19600-19699. Run in screen; the log ends K217F-END. Cleanup: remove $R.
# test_u1_flush_direct_mounted.py exits 2 here (it needs arguments and a fault tree): run4b.sh runs it.
R=/tmp/efs-k217; L=$R/logs; D=$HOME/efs-deps/libfuse; mkdir -p $L $R/gtmp
export EFS_FUSE_PREFIX=$D PKG_CONFIG_PATH=$D/lib64/pkgconfig LD_LIBRARY_PATH=$D/lib64
tw() { while ss -tanH state time-wait | awk '{print $3}' | sed 's/.*://' | awk -v a=19600 -v b=19699 '$1>=a&&$1<=b' | grep -q .; do sleep 5; done; }
one() { # label script [args]
  local label=$1 d=$R/gtmp/$1 t0 rc; shift; mkdir -p $d; tw; t0=$(date +%s.%N)
  (cd $T && TMPDIR=$d EFS_EVIDENCE_PORTS=19600-19699 timeout -k 30 900 python3 -u scripts/evidence/k185/gate_ports.py "$@" > $L/$label.log 2>&1 < /dev/null); rc=$?
  echo "RUN $label rc=$rc wall=$(echo "$(date +%s.%N) - $t0" | bc | cut -c1-5)s $(tail -n 1 $L/$label.log | cut -c1-150)"
}
unit() { # label env... -- script [args]
  local label=$1 rc; shift
  (cd $T && TMPDIR=$R/gtmp env "$@" > $L/$label.log 2>&1 < /dev/null); rc=$?
  echo "UNIT $label rc=$rc reports=$(grep -cE 'WARNING: ThreadSanitizer|ERROR: AddressSanitizer|runtime error:|ERROR: LeakSanitizer' $L/$label.log)"; [ $rc = 0 ] || grep -m4 -E 'error:|Error|FAIL' $L/$label.log | cut -c1-250
}
T=$R/head; mkdir -p $T && (cd $T && tar xzf $HOME/efs-base-6ede10a1e.tar.gz && gzip -dc $R/fix.diff.gz | git apply --binary -p1 --whitespace=nowarn) || { echo TREE-FAIL; echo K217F-END; exit 1; }
(cd $T && nice -n 10 make -j16 EFS_GIT_ID=2b541483d all tests/faults/efsd tests/faults/fullwait-client tests/faults/mapttl-client > $L/build.log 2>&1); rc=$?
echo "BUILD rc=$rc gcc=$(gcc -dumpversion) python=$(python3 -V 2>&1) warnings=$(grep -c 'warning:' $L/build.log) in-write.c=$(grep -cE 'src/client/write\.c.*warning:' $L/build.log) $(cd $T && sha256sum efs-fuse efsd tests/faults/fullwait-client | cut -c1-12 | tr '\n' ' ')"
[ $rc = 0 ] || { grep -m5 error: $L/build.log; echo K217F-END; exit 1; }
for n in 1 2 3; do one dropped-read-$n tests/test_k217_dropped_read.py; done
for t in k201_mounted k201_forced_unmount k201_twoends k176_full_store k212_append_read u1_flush_direct_mounted k106_halt_fsync_live; do one $t tests/test_$t.py; done
one k201_mounted-dropped tests/test_k201_mounted.py dropped
for t in k201_ordered_size put_window_callers k38_stale_span_replay u1_owned_write writer_fence_merge client_memory append_prepared k170_replay_refusal k122_report_loop k122_flush_direct pub_units k171_unit_gate k38_report_bound k185_read meta_flush_batch create_retry_ack create_retry_identity get_integrity k150_collector k32_entry_count put_drain namespace_bounds stage_evict_lru; do unit $t timeout 900 python3 tests/test_$t.py; done
for c in "node_waiter_cut halted" "node_waiter_cut slow" "node_waiter_cut two" "k114_read_sites getchunks" "k114_read_sites query" "k114_read_sites pinned" "k120_flock_resend parked" "k120_flock_resend granted" "k120_flock_resend leader"; do set -- $c; one $1-$2 tests/test_$1.py $2; done
for s in thread address,undefined; do
  n=${s%%,*}; B=$R/san-$n; mkdir -p $B; printf '#!/bin/sh\nexec /usr/bin/cc -fsanitize=%s -fno-sanitize-recover=all -g "$@"\n' $s > $B/cc; chmod +x $B/cc
  for t in put_window_callers k38_stale_span_replay u1_owned_write writer_fence_merge client_memory append_prepared; do unit $n-$t PATH=$B:$PATH CC=$B/cc timeout 900 python3 tests/test_$t.py; done
done
unit thread-k201 EFS_TEST_TSAN=1 timeout 900 python3 tests/test_k201_ordered_size.py
unit address-k201 EFS_TEST_SANITIZE=1 timeout 900 python3 tests/test_k201_ordered_size.py
echo K217F-END
