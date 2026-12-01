# K217 mounted run (a Linux host with FUSE). Prerequisites in $R: base.diff.gz and fix.diff.gz, gzipped
# `git diff --binary 6ede10a1e 042fdb605` and `... 6ede10a1e 6bb662d3f`; test_k217_dropped_read.py from the head;
# $HOME/efs-base-6ede10a1e.tar.gz. Ports 19600-19699 must be free. Run in screen; the log ends K217-END.
# Cleanup: remove $R. D below is a private libfuse (fcstor004's system fuse3 is too old).
R=/tmp/efs-k217; L=$R/logs; D=$HOME/efs-deps/libfuse; mkdir -p $L $R/gtmp
export EFS_FUSE_PREFIX=$D PKG_CONFIG_PATH=$D/lib64/pkgconfig LD_LIBRARY_PATH=$D/lib64
build() { # tree diff id
  local T=$R/$1 rc
  [ -d $T ] || { mkdir -p $T && (cd $T && tar xzf $HOME/efs-base-6ede10a1e.tar.gz && gzip -dc $R/$2 | git apply --binary -p1 --whitespace=nowarn) || { echo TREE-FAIL $1; return 1; }; }
  (cd $T && nice -n 10 make -j16 EFS_GIT_ID=$3 all tests/faults/efsd tests/faults/fullwait-client tests/faults/mapttl-client > $L/build-$1.log 2>&1); rc=$?
  echo "BUILD $1 rc=$rc warnings=$(grep -c 'warning:' $L/build-$1.log) in-read-write=$(grep -cE 'src/client/(read|write)\.c.*warning:' $L/build-$1.log) $(cd $T && sha256sum efs-fuse efsd tests/faults/fullwait-client | cut -c1-12 | tr '\n' ' ')"; [ $rc = 0 ] || { grep -m5 error: $L/build-$1.log; return 1; }
}
tw() { while ss -tanH state time-wait | awk '{print $3}' | sed 's/.*://' | awk -v a=$1 -v b=$2 '$1>=a&&$1<=b' | grep -q .; do sleep 5; done; }
one() { # tree label ports script [args]
  local T=$R/$1 label=$2 p=$3 d=$R/gtmp/$2 t0 rc; shift 3; mkdir -p $d; tw ${p%-*} ${p#*-}; t0=$(date +%s.%N)
  (cd $T && TMPDIR=$d EFS_EVIDENCE_PORTS=$p timeout -k 30 900 python3 -u scripts/evidence/k185/gate_ports.py "$@" > $L/$label.log 2>&1 < /dev/null); rc=$?
  echo "RUN $label rc=$rc wall=$(echo "$(date +%s.%N) - $t0" | bc | cut -c1-5)s"
}
build base base.diff.gz 042fdb605 && build head fix.diff.gz 6bb662d3f || { echo K217-END; exit 1; }
cp $R/test_k217_dropped_read.py $R/base/tests/
for n in 1 2 3; do one base base-$n 19600-19699 tests/test_k217_dropped_read.py; grep -hE 'AssertionError' $L/base-$n.log | cut -c1-220; done
for n in 1 2 3 4 5; do one head solo-$n 19600-19699 tests/test_k217_dropped_read.py; grep -hE '^K217|AssertionError' $L/solo-$n.log | cut -c1-220; done
for r in 1 2 3; do for k in 0 1 2 3 4 5 6 7; do one head par-$r-$k $((19600+k*12))-$((19611+k*12)) tests/test_k217_dropped_read.py & done; wait; done
for t in k201_mounted k201_forced_unmount k201_twoends k176_full_store k212_append_read read_own_bytes k185_read_truncate k187_held_read_grow k195_read_unflushed_truncate k188_flush_after_truncate; do
  one head $t 19600-19699 tests/test_$t.py; tail -n 1 $L/$t.log | cut -c1-200; done
one head k201_dropped 19600-19699 tests/test_k201_mounted.py dropped; tail -n 1 $L/k201_dropped.log | cut -c1-200
for n in 1 2; do one head two-mount-$n 19600-19699 scripts/evidence/k212/two_mount.py; grep -hE '^FAIL|POSIX 2-client' $L/two-mount-$n.log | cut -c1-200; done
for t in get_integrity read_cache_reuse fence_read get_pool_budget k185_read rdcache_steal k122_report_loop k171_unit_gate k201_ordered_size k38_stale_span_replay k38_report_bound pub_units fold_observation append_prepared client_memory pressure_signals pressure_admission write_privileges make_test_recipe; do
  (cd $R/head && TMPDIR=$R/gtmp timeout 900 python3 tests/test_$t.py > $L/u-$t.log 2>&1); echo "UNIT $t rc=$?"; done
echo K217-END
