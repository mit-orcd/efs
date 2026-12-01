# K217 second run, the tested head (fcstor004): the mounted test on base and head, 5 solo and 3 x 8 parallel runs, the
# mounted and unit tests that must stay green, sanitized harnesses. Run run.sh first (it builds $R/base). Prerequisites
# in $R: fix2.diff.gz (gzipped `git diff --binary 6ede10a1e 1bb3b5acc`) and writer_image_probe.py from
# scripts/evidence/k212. Ports 19600-19699. Run in screen; the log ends K217-END2. Cleanup: remove $R.
R=/tmp/efs-k217; L=$R/logs2; D=$HOME/efs-deps/libfuse; mkdir -p $L $R/gtmp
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
T=$R/head2; mkdir -p $T && (cd $T && tar xzf $HOME/efs-base-6ede10a1e.tar.gz && gzip -dc $R/fix2.diff.gz | git apply --binary -p1 --whitespace=nowarn) || { echo TREE-FAIL; echo K217-END2; exit 1; }
cp $R/writer_image_probe.py $T/scripts/evidence/k212/
build head2 1bb3b5acc || { echo K217-END2; exit 1; }
# base (042fdb605, built by run.sh) with the head's test: each round on its own
cp $T/tests/test_k217_dropped_read.py $R/base/tests/
for h in before after hole; do one base base-$h 19600-19699 tests/test_k217_dropped_read.py $h; grep -hE 'AssertionError' $L/base-$h.log | cut -c1-220; done
for n in 1 2 3 4 5; do one head2 solo-$n 19600-19699 tests/test_k217_dropped_read.py; tail -n 1 $L/solo-$n.log | cut -c1-200; done
for r in 1 2 3; do for k in 0 1 2 3 4 5 6 7; do one head2 par-$r-$k $((19600+k*12))-$((19611+k*12)) tests/test_k217_dropped_read.py & done; wait; done
for t in k201_mounted k201_forced_unmount k201_twoends k176_full_store k212_append_read; do one head2 $t 19600-19699 tests/test_$t.py; tail -n 1 $L/$t.log | cut -c1-200; done
one head2 k201_dropped 19600-19699 tests/test_k201_mounted.py dropped; tail -n 1 $L/k201_dropped.log | cut -c1-200
one head2 probe 19600-19699 scripts/evidence/k212/writer_image_probe.py; grep -h '^run \|Error' $L/probe.log | cut -c1-300
for t in k201_ordered_size k38_stale_span_replay k185_read k38_report_bound pub_units k122_report_loop k171_unit_gate; do
  (cd $T && TMPDIR=$R/gtmp timeout 900 python3 tests/test_$t.py > $L/u-$t.log 2>&1); echo "UNIT $t rc=$?"; done
# Sanitizers: K201 has its own switch; K38 reads CC; K185 calls `cc`, so a wrapper on PATH adds the flags.
for s in thread address,undefined; do
  n=${s%%,*}; B=$R/san-$n; mkdir -p $B; printf '#!/bin/sh\nexec /usr/bin/cc -fsanitize=%s -fno-sanitize-recover=all -g "$@"\n' $s > $B/cc; chmod +x $B/cc
  for t in k38_stale_span_replay k185_read; do
    (cd $T && PATH=$B:$PATH CC=$B/cc TMPDIR=$R/gtmp timeout 900 python3 tests/test_$t.py > $L/$n-$t.log 2>&1); rc=$?
    echo "SAN $n $t rc=$rc reports=$(grep -cE 'WARNING: ThreadSanitizer|ERROR: AddressSanitizer|runtime error:|ERROR: LeakSanitizer' $L/$n-$t.log)"; done
done
(cd $T && EFS_TEST_TSAN=1 TMPDIR=$R/gtmp timeout 900 python3 tests/test_k201_ordered_size.py > $L/thread-k201.log 2>&1); echo "SAN thread k201_ordered_size rc=$? reports=$(grep -c 'WARNING: ThreadSanitizer' $L/thread-k201.log)"
(cd $T && EFS_TEST_SANITIZE=1 TMPDIR=$R/gtmp timeout 900 python3 tests/test_k201_ordered_size.py > $L/address-k201.log 2>&1); echo "SAN address k201_ordered_size rc=$? reports=$(grep -cE 'ERROR: AddressSanitizer|runtime error:|ERROR: LeakSanitizer' $L/address-k201.log)"
echo K217-END2
