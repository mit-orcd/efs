# K217 last run (fcstor004): c434334b1 with the budget-row commit on top (run as build id 3ca5ae088). The harnesses and mounted tests last run at 6bb662d3f, and the
# source-slicing harnesses that need Linux. Prerequisite in $R: fix3.diff.gz (gzipped
# `git diff --binary 6ede10a1e <that tip>`). Ports 19600-19699. Run in screen; the log ends K217-END5. Cleanup: remove $R.
R=/tmp/efs-k217; L=$R/logs5; D=$HOME/efs-deps/libfuse; mkdir -p $L $R/gtmp
export EFS_FUSE_PREFIX=$D PKG_CONFIG_PATH=$D/lib64/pkgconfig LD_LIBRARY_PATH=$D/lib64
build() { # tree id
  local T=$R/$1 rc
  (cd $T && nice -n 10 make -j16 EFS_GIT_ID=$2 all tests/faults/efsd tests/faults/fullwait-client tests/faults/mapttl-client > $L/build-$1.log 2>&1); rc=$?
  echo "BUILD $1 rc=$rc warnings=$(grep -c 'warning:' $L/build-$1.log) in-read-write=$(grep -cE 'src/client/(read|write)\.c.*warning:' $L/build-$1.log) $(cd $T && sha256sum efs-fuse efsd tests/faults/fullwait-client | cut -c1-12 | tr '\n' ' ')"; [ $rc = 0 ] || { grep -m5 error: $L/build-$1.log; return 1; }
}
tw() { while ss -tanH state time-wait | awk '{print $3}' | sed 's/.*://' | awk -v a=$1 -v b=$2 '$1>=a&&$1<=b' | grep -q .; do sleep 5; done; }
one() { # tree label ports script [args]
  local T=$R/$1 label=$2 p=$3 d=$R/gtmp/$2 t0 rc; shift 3; mkdir -p $d; tw ${p%-*} ${p#*-}; t0=$(date +%s.%N)
  (cd $T && TMPDIR=$d EFS_EVIDENCE_PORTS=$p timeout -k 30 900 python3 -u scripts/evidence/k185/gate_ports.py "$@" > $L/$label.log 2>&1 < /dev/null); rc=$?
  echo "RUN $label rc=$rc wall=$(echo "$(date +%s.%N) - $t0" | bc | cut -c1-5)s"
}
T=$R/tip; mkdir -p $T && (cd $T && tar xzf $HOME/efs-base-6ede10a1e.tar.gz && gzip -dc $R/fix3.diff.gz | git apply --binary -p1 --whitespace=nowarn) || { echo TREE-FAIL; echo K217-END5; exit 1; }
build tip 3ca5ae088 || { echo K217-END5; exit 1; }
for t in get_integrity read_cache_reuse fence_read get_pool_budget rdcache_steal fold_observation append_prepared client_memory pressure_signals pressure_admission write_privileges make_test_recipe create_retry_ack k150_collector k32_entry_count meta_flush_batch report_orphan report_span_base k201_ordered_size k38_stale_span_replay k185_read; do
  (cd $T && TMPDIR=$R/gtmp timeout 900 python3 tests/test_$t.py > $L/u-$t.log 2>&1); echo "UNIT $t rc=$?"; done
for t in k217_dropped_read read_own_bytes k185_read_truncate k187_held_read_grow k195_read_unflushed_truncate k188_flush_after_truncate; do one tip $t 19600-19699 tests/test_$t.py; tail -n 1 $L/$t.log | cut -c1-200; done
for n in 1 2; do one tip two-mount-$n 19600-19699 scripts/evidence/k212/two_mount.py; grep -hE '^FAIL|POSIX 2-client' $L/two-mount-$n.log | cut -c1-200; done
# The two blocks below ran as separate commands after the script above, on the same tree.
# The 31 cases of two harnesses that take a case name:
cd $T; n=0; bad=0
for c in $(sed -n -E 's/^\tpython3 (tests\/test_(k114_read_sites|node_waiter_cut)\.py) ([a-z_]+)$/\1:\3/p' Makefile); do
  n=$((n+1)); TMPDIR=$R/gtmp timeout 300 python3 ${c%:*} ${c#*:} > $L/u-$(basename ${c%:*} .py)-${c#*:}.log 2>&1 || { bad=$((bad+1)); echo "FAIL $c: $(tail -n 2 $L/u-$(basename ${c%:*} .py)-${c#*:}.log | cut -c1-200)"; }
done; echo "cases=$n failed=$bad"
# K38 and K185 under both sanitizer sets, through a compiler wrapper whose use is counted:
for s in thread address,undefined; do
  n=${s%%,*}; B=$R/san5-$n; mkdir -p $B; : > $B/used
  printf '#!/bin/sh\necho "$*" >> %s\nexec /usr/bin/cc -fsanitize=%s -fno-sanitize-recover=all -g "$@"\n' $B/used $s > $B/cc; chmod +x $B/cc
  for t in k38_stale_span_replay k185_read; do
    : > $B/used; PATH=$B:$PATH CC=$B/cc TMPDIR=$R/gtmp timeout 900 python3 tests/test_$t.py > $L/$n-$t.log 2>&1; rc=$?
    echo "SAN $n $t rc=$rc compiles-through-wrapper=$(grep -c . $B/used) reports=$(grep -cE 'WARNING: ThreadSanitizer|ERROR: AddressSanitizer|runtime error:|ERROR: LeakSanitizer' $L/$n-$t.log)"; done
done
echo K217-END5
