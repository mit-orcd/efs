#!/bin/sh
# chain.sh RUNDIR: the K223 host checks. RUNDIR/in holds this file, scripts/evidence/k219/build.sh,
# scripts/evidence/rejoin-wait/k109-rep.sh (commit e8514eb5a) and devel.patch.gz and head.patch.gz as build.sh's
# header says (devel is 09c8e12f6). Builds both trees; runs head's two unit harnesses on devel's sources (red) and on
# head; every harness that slices a changed function; the K109 long test alone, three times per tree; the K109
# --sigstop stop series, 8 at once per tree, trees interleaved, 14 rounds, unsampled; on head make test, the stop
# paths' sanitizer entries and the peer pool harness under TSan and ASan/UBSan. Result lines and DONE in
# RUNDIR/out/chain.txt. Needs unprivileged user namespaces. Delete RUNDIR afterwards.
R=$1; O=$R/out/chain.txt
sh $R/in/build.sh $R "devel head" > $R/build.txt 2>&1 || { cat $R/build.txt > $O; echo "DONE build failed" >> $O; exit 1; }
grep -E "^(devel|head):" $R/build.txt > $O
. $R/env
ns() { unshare -rnmpf --mount-proc --propagation slave --kill-child sh -c "ip link set lo up && exec $*"; }
rm -rf $R/redtree; cp -a $R/devel $R/redtree
cp $R/head/tests/test_tcp_recv_timeout.c $R/head/tests/test_peer_pool_deadline.py $R/redtree/tests/
for t in redtree head; do
  cd $R/$t || exit 1
  make tests/test_tcp_recv_timeout > $R/out/recv-build-$t.log 2>&1 || echo "$t recv build failed" >> $O
  s=$(date +%s.%N); timeout -k 10 120 ./tests/test_tcp_recv_timeout > $R/out/recv-$t.log 2>&1; rc=$?
  echo "$t tcp_recv_timeout rc=$rc s=$(echo "$(date +%s.%N) - $s" | bc) $(tail -1 $R/out/recv-$t.log | cut -c1-200)" >> $O
  s=$(date +%s.%N); timeout -k 10 120 python3 tests/test_peer_pool_deadline.py > $R/out/pool-$t.log 2>&1; rc=$?
  echo "$t peer_pool_deadline rc=$rc s=$(echo "$(date +%s.%N) - $s" | bc) $(grep -m1 -E 'AssertionError|K223' $R/out/pool-$t.log | cut -c1-200)" >> $O
done
cd $R/head || exit 1
# test_node_waiter_cut.py takes a case argument; make test below runs all its cases.
for f in $(grep -lE "efs_recv_all|efs_conn_declare|efs_recv_msg|peer_connect|sd_raft" tests/*.py | grep -v node_waiter_cut); do
  timeout -k 10 300 python3 $f > $R/out/slice-$(basename $f .py).log 2>&1; echo "slice $f rc=$?" >> $O
done
for i in 1 2 3; do for t in devel head; do
  cd $R/$t || exit 1; s=$(date +%s.%N)
  ns timeout -k 30 300 python3 tests/test_k109_stalled_member_unmount.py > $R/out/k109-$t-$i.log 2>&1; rc=$?
  echo "k109 test $t run $i rc=$rc s=$(echo "$(date +%s.%N) - $s" | bc)" >> $O
done; done
for t in devel head; do mkdir -p $R/n/$t && ln -sfn $R/$t $R/n/$t/tree; done
sed "s|^export EFS_FUSE_PREFIX=.*|export EFS_FUSE_PREFIX=$R/fuse|" $R/in/k109-rep.sh > $R/in/rep.sh
O=$R/out/rep K109_CASE='--sigstop --runs 1 --keep' bash $R/in/rep.sh 14 8 $R/n/devel/tree $R/n/head/tree > $R/out/rep.log 2>&1
echo "series rc=$?" >> $O
cd $R/head || exit 1
s=$(date +%s); timeout -k 60 1800 make -k -j16 test > $R/out/make-test.log 2>&1
echo "make test rc=$? s=$(($(date +%s) - s))" >> $O
for m in tsan asan; do
  for e in k109_stalled_member stop_blocked_stderr k205_forward_cut_live heartbeat_shutdown storage_fence_members; do
    grep -q "^$e|" tests/sanitizer_check.sh || continue
    EFS_SAN_ONLY=$e ns timeout -k 30 900 bash tests/sanitizer_check.sh $m > $R/out/san-$e-$m.log 2>&1
    echo "$e $m rc=$? $(tail -1 $R/out/san-$e-$m.log | cut -c1-160)" >> $O
  done
done
for f in thread address,undefined; do
  CC="gcc -fsanitize=$f -fno-sanitize-recover=all" timeout -k 10 300 python3 tests/test_peer_pool_deadline.py > $R/out/pool-san-$f.log 2>&1
  echo "peer pool -fsanitize=$f rc=$? reports=$(grep -cE 'WARNING: ThreadSanitizer|ERROR: AddressSanitizer|runtime error' $R/out/pool-san-$f.log)" >> $O
done
echo DONE >> $O
