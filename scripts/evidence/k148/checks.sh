#!/bin/sh
# checks.sh RUNDIR: make test, the stack-frame check and the report-wait sanitizer entries of the built tree
# RUNDIR/head, then the probe tree (head plus RUNDIR/in/probe.py) and its brief and stop runs. Result: out/checks.txt.
R=$1; O=$R/out/checks.txt; . $R/env
cd $R/head || exit 1
ns() { unshare -rnm sh -c 'ip link set lo up && mount -t tmpfs none /dev/infiniband && exec "$@"' sh "$@"; }
# first, brief again with the driver that also makes the same rename() once more after an errno
cp $R/in/split.py scripts/evidence/k148/split.py
EFS_EVIDENCE_PORTS=19200-19299 EFS_EVIDENCE_REUSE=1 ns timeout -k 30 900 python3 scripts/evidence/k185/gate_ports.py \
  scripts/evidence/k148/split.py brief 10 1 > $R/out/retry-brief.log 2>&1
echo "retry brief rc=$?" >> $O
s=$(date +%s); ns timeout -k 30 1500 make -k -j16 test > $R/out/make-test.log 2>&1; echo "make-test rc=$? $(($(date +%s)-s))s" >> $O
python3 tests/test_txn_stack_frames.py > $R/out/stack.log 2>&1; echo "stack-frames rc=$? $(tail -1 $R/out/stack.log)" >> $O
for m in tsan asan; do
  EFS_SAN_ONLY=k165_report_wait unshare -rn timeout -k 30 900 bash tests/sanitizer_check.sh $m > $R/out/san-$m.log 2>&1
  echo "k165_report_wait $m rc=$? $(tail -1 $R/out/san-$m.log)" >> $O
done
mkdir -p $R/probe && cp -a $R/head/. $R/probe/ && cd $R/probe && python3 $R/in/probe.py && make -j20 tests/faults/efsd > $R/out/build-probe.log 2>&1
echo "probe build rc=$? efsd $(sha256sum tests/faults/efsd | cut -c1-16)" >> $O
for k in brief stop; do
  EFS_EVIDENCE_PORTS=19200-19299 EFS_EVIDENCE_REUSE=1 ns timeout -k 30 900 python3 scripts/evidence/k185/gate_ports.py \
    scripts/evidence/k148/split.py $k 10 1 > $R/out/probe-$k.log 2>&1
  echo "probe $k rc=$?" >> $O
done
echo DONE >> $O
