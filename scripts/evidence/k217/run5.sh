# K217 re-dirtied tail (fcstor004): the fix, and the same tests over devel's src/client/write.c. Prerequisites: a base
# archive $HOME/efs-base-6ede10a1e.tar.gz and, in $R, fix.diff.gz (gzipped
# `git diff --binary 6ede10a1e 66db471a7 -- . ':!graphify-out'`) and devel-write.c.gz (gzipped
# `git show d0b45490d:src/client/write.c`). libfuse 3.12 or newer under $HOME/efs-deps/libfuse. Ports 19600-19699.
# Run in screen; the log ends K217T-END. Cleanup: remove $R.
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
tree() { mkdir -p $R/$1 && (cd $R/$1 && tar xzf $HOME/efs-base-6ede10a1e.tar.gz && gzip -dc $R/fix.diff.gz | git apply --binary -p1 --whitespace=nowarn); }
tree head && tree dev && gzip -dc $R/devel-write.c.gz > $R/dev/src/client/write.c && tree faults || { echo TREE-FAIL; echo K217T-END; exit 1; }
T=$R/head
for t in head dev; do
  (cd $R/$t && nice -n 10 make -j16 EFS_GIT_ID=$t all tests/faults/efsd tests/faults/fullwait-client tests/faults/mapttl-client > $L/build-$t.log 2>&1); rc=$?
  echo "BUILD $t rc=$rc gcc=$(gcc -dumpversion) python=$(python3 -V 2>&1) warnings=$(grep -c 'warning:' $L/build-$t.log) in-write.c=$(grep -cE 'src/client/write\.c.*warning:' $L/build-$t.log) $(cd $R/$t && sha256sum efs-fuse efsd tests/faults/fullwait-client | cut -c1-12 | tr '\n' ' ')"
  [ $rc = 0 ] || { grep -m5 error: $L/build-$t.log; echo K217T-END; exit 1; }
done
for n in 1 2 3 4 5; do one tail-$n tests/test_k201_mounted.py tail; done
one window tests/test_k201_mounted.py window
one window-tail tests/test_k201_mounted.py window tail
T=$R/dev; for n in 1 2 3; do one dev-tail-$n tests/test_k201_mounted.py tail; done; one dev-window tests/test_k201_mounted.py window; T=$R/head
for t in k217_dropped_read k201_mounted k201_forced_unmount k201_twoends k176_full_store k212_append_read; do one $t tests/test_$t.py; done
# K106 is intermittent (its row): three runs on each build.
for n in 1 2 3; do for b in head dev; do T=$R/$b; one k106-$b-$n tests/test_k106_halt_fsync_live.py; done; done; T=$R/head
one k201_mounted-dropped tests/test_k201_mounted.py dropped
(cd $R/faults && nice -n 10 make -j16 EFS_FAULTS=1 EFS_GIT_ID=faults efs-fuse efs-mgmt tests/faults/efsd > $L/build-faults.log 2>&1); echo "BUILD faults rc=$?"
for v in plain zero restart; do
  a=; [ $v = plain ] || a=--$v; d=$R/gtmp/u1-$v; mkdir -p $d; tw
  (cd $R/head && TMPDIR=$d EFS_EVIDENCE_PORTS=19600-19699 timeout -k 30 300 python3 -u scripts/evidence/k185/gate_ports.py tests/test_u1_flush_direct_mounted.py --work $d/efs-U1-$v --out $L/u1-$v --build-root $R/faults --source-id faults $a > $L/u1-$v.log 2>&1 < /dev/null); rc=$?
  echo "RUN u1-$v rc=$rc $(tail -n 1 $L/u1-$v.log | cut -c1-200)"
done
U="k201_ordered_size put_window_callers k38_stale_span_replay u1_owned_write writer_fence_merge fold_observation k122_flush_direct k170_drain_scratch k170_replay_refusal k170_open_flush k171_reclaim_count k176_flush_park pressure_cohort replay_fan_budget u1_refusal_error client_memory append_prepared k122_report_loop pub_units k171_unit_gate k38_report_bound k185_read meta_flush_batch"
for t in $U; do unit $t timeout 900 python3 tests/test_$t.py; done
for c in "node_waiter_cut halted" "node_waiter_cut slow" "node_waiter_cut two" "k114_read_sites getchunks" "k114_read_sites query" "k114_read_sites pinned"; do set -- $c; one $1-$2 tests/test_$1.py $2; done
for s in thread address,undefined; do
  n=${s%%,*}; B=$R/san-$n; mkdir -p $B; printf '#!/bin/sh\nexec /usr/bin/cc -fsanitize=%s -fno-sanitize-recover=all -g "$@"\n' $s > $B/cc; chmod +x $B/cc
  for t in put_window_callers k38_stale_span_replay u1_owned_write writer_fence_merge fold_observation k122_flush_direct; do unit $n-$t PATH=$B:$PATH CC=$B/cc timeout 900 python3 tests/test_$t.py; done
done
unit thread-k201 EFS_TEST_TSAN=1 timeout 900 python3 tests/test_k201_ordered_size.py
unit address-k201 EFS_TEST_SANITIZE=1 timeout 900 python3 tests/test_k201_ordered_size.py
unit thread-putwin EFS_TEST_TSAN=1 timeout 900 python3 tests/test_put_window_callers.py fail
echo K217T-END
