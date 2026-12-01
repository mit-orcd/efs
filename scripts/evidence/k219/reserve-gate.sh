#!/bin/sh
# reserve-gate.sh RUNDIR: the K219 reservation fix head. RUNDIR/in holds build.sh, others.py, others.sh and
# others.patch.gz. Build, make -k test, the three forced append cases (10 held, 3 controls, one kept sample), sanitizer
# builds of the touched harnesses. One line a step in RUNDIR/out/gate.txt, then DONE.
R=$1; O=$R/out/gate.txt
K="reserve reserve-unaligned batch"
sh $R/in/build.sh $R others >> $O 2>&1 || { echo DONE >> $O; exit 1; }
. $R/env
cd $R/others || exit 1
s=$(date +%s)
unshare -rnm sh -c 'ip link set lo up && mount -t tmpfs none /dev/infiniband && exec "$@"' sh timeout -k 30 1500 make -k -j16 test > $R/out/make-test.log 2>&1
echo "make-test rc=$? $(($(date +%s)-s))s" >> $O
sha256sum tests/faults/efsd efs-fuse src/server/raft_host.c > $R/out/builds.txt
cut -c1-16,65- $R/out/builds.txt >> $O
sh $R/in/others.sh $R "$K" 10
sh $R/in/others.sh $R "$K" 3 control
mkdir -p $R/out/full && mv $R/out/others-*.log $R/out/series.txt $R/out/full/
echo "series done" >> $O
EFS_K219_KEEP=1 sh $R/in/others.sh $R "$K" 1
echo "samples done" >> $O
cd $R/others || exit 1
for v in plain: asan:'-g -fsanitize=address,undefined -fno-sanitize-recover=all' tsan:'-g -fsanitize=thread'; do
  n=${v%%:*}; mkdir -p $R/cc-$n; printf '#!/bin/sh\nexec /usr/bin/gcc %s "$@"\n' "${v#*:}" > $R/cc-$n/cc; chmod +x $R/cc-$n/cc
  for t in test_append_prepare_batch test_append_cohort test_k191_close_step test_deferred_close_route test_append_catchup_host; do
    s=$(date +%s); PATH=$R/cc-$n:$PATH timeout -k 30 900 python3 tests/$t.py > $R/out/san-$n-$t.log 2>&1
    echo "$n $t rc=$? $(($(date +%s)-s))s" >> $O
  done
done
python3 tests/test_txn_stack_frames.py > $R/out/stack-frames.log 2>&1; echo "stack-frames rc=$? $(tail -1 $R/out/stack-frames.log)" >> $O
echo DONE >> $O
