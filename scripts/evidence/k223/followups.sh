#!/bin/sh
# followups.sh RUNDIR: host checks of the K223 follow-ups (the stop wakes busy-slot waiters, refuses before connect()).
# RUNDIR/in holds this file, scripts/evidence/k219/build.sh and devel.patch.gz and head.patch.gz as build.sh's header
# says. Builds both trees; runs head's peer pool harness on devel's sources (red) and on head; the K223 mutants; every
# harness that includes peer_pool.c; that harness 40 times under TSan and ASan/UBSan; the K109 long test three times;
# make test; the stop paths' sanitizer entries. Result lines and DONE in RUNDIR/out/chain.txt. Needs unprivileged user
# namespaces. Delete RUNDIR afterwards.
R=$1; O=$R/out/chain.txt
sh $R/in/build.sh $R "devel head" > $R/build.txt 2>&1 || { mkdir -p $R/out; cat $R/build.txt > $O; echo "DONE build failed" >> $O; exit 1; }
grep -E "^(devel|head):" $R/build.txt > $O
. $R/env
ns() { unshare -rnmpf --mount-proc --propagation slave --kill-child sh -c "ip link set lo up && exec $*"; }
rm -rf $R/redtree; cp -a $R/devel $R/redtree
cp $R/head/tests/test_peer_pool_deadline.py $R/redtree/tests/
for t in redtree head; do
  cd $R/$t || exit 1
  s=$(date +%s.%N); timeout -k 10 120 python3 tests/test_peer_pool_deadline.py > $R/out/pool-$t.log 2>&1; rc=$?
  echo "$t peer_pool_deadline rc=$rc s=$(echo "$(date +%s.%N) - $s" | bc) $(grep -m1 -E 'Assertion|K223' $R/out/pool-$t.log | cut -c1-260)" >> $O
done
cd $R/head || exit 1
timeout -k 10 600 python3 scripts/evidence/k223/mutants.py $R/head > $R/out/mutants.log 2>&1
echo "mutants rc=$? killed=$(grep -c ' killed' $R/out/mutants.log) survived=$(grep -c SURVIVED $R/out/mutants.log)" >> $O
for f in $(grep -l "peer_pool.c" tests/*.py); do
  timeout -k 10 300 python3 $f > $R/out/slice-$(basename $f .py).log 2>&1; echo "slice $f rc=$?" >> $O
done
for f in thread address,undefined; do
  ok=0; i=0
  while [ $i -lt 40 ]; do
    i=$((i + 1))
    CC="gcc -fsanitize=$f -fno-sanitize-recover=all" timeout -k 10 300 python3 tests/test_peer_pool_deadline.py > $R/out/pool-san.log 2>&1 &&
      ! grep -qE 'WARNING: ThreadSanitizer|ERROR: AddressSanitizer|runtime error' $R/out/pool-san.log && ok=$((ok + 1))
  done
  echo "peer pool -fsanitize=$f clean=$ok/40" >> $O
done
for i in 1 2 3; do
  s=$(date +%s.%N)
  ns timeout -k 30 300 python3 tests/test_k109_stalled_member_unmount.py > $R/out/k109-$i.log 2>&1; rc=$?
  echo "k109 test head run $i rc=$rc s=$(echo "$(date +%s.%N) - $s" | bc)" >> $O
done
s=$(date +%s); timeout -k 60 1800 make -k -j16 test > $R/out/make-test.log 2>&1
echo "make test rc=$? s=$(($(date +%s) - s))" >> $O
for m in tsan asan; do
  for e in k109_stalled_member stop_blocked_stderr k205_forward_cut_live heartbeat_shutdown storage_fence_members; do
    grep -q "^$e|" tests/sanitizer_check.sh || continue
    EFS_SAN_ONLY=$e ns timeout -k 30 900 bash tests/sanitizer_check.sh $m > $R/out/san-$e-$m.log 2>&1
    echo "$e $m rc=$? $(tail -1 $R/out/san-$e-$m.log | cut -c1-160)" >> $O
  done
done
echo DONE >> $O
