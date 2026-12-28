#!/bin/bash
# K598 on fstor007 (RDMA hardware, mounts). usage: job.sh SHA   with R, the run directory, set by launch.sh.
# Builds trees from the shared source repository: red (the two red commits), base (the trial head), new (SHA), san;
# and old (1.0.1) for the take-over. Every step's log is $R/NAME.log; one line per step goes to stdout. Removes nothing.
set -u
sha=$1
BASE=$2 RED=$3 OLD=156e831bb7bd
export TMPDIR=$R/tmp EFS_STORE_ROOT=$R/store EFS_MOUNT_ROOT=/data1/efs/mounts/$(basename $R) EFS_EVIDENCE_PORTS=23100-23999
mkdir -p $TMPDIR $EFS_STORE_ROOT $EFS_MOUNT_ROOT
step() { n=$1; shift; t=$(date +%s); "$@" < /dev/null > $R/$n.log 2>&1; rc=$?
  echo "$n rc=$rc secs=$(($(date +%s)-t)) | $(tail -n 1 $R/$n.log | cut -c1-200)"; }
G=$HOME/orcd/scratch/efs/efs-src.git
# send-src.sh: a commit whose history the shared repository lacks arrives as branch src/<12>-tree (same tree).
tree() { c=$2; git -C $G cat-file -e "$c^{commit}" 2>/dev/null || c=src/${2:0:12}-tree
  mkdir -p $R/$1 && git -C $G archive $c | tar -x -C $R/$1; [ -f $R/$1/Makefile ] || { echo "no source for $2"; exit 1; }; }
build() { ( cd $R/$1 && shift && nice make -j8 "$@" ); }
tree new $sha; tree base $BASE; tree red $RED; tree old $OLD
step red-build build red tests/test_store_overwrite
step red-copies timeout 300 $R/red/tests/test_store_overwrite
grep -h 'K598:\|Assertion' $R/red-copies.log
for t in new base; do step build-$t build $t all tests/faults/efsd; done
# Mounted write and read back over both transports on both builds, the drives compared.
for t in base new; do for tr in rdma tcp; do
  if [ $tr = rdma ]; then dev=mlx5_0; else dev=; fi
  step cell-$t-$tr env EFS_TRANSPORT=$tr ${dev:+EFS_RDMA_DEV=$dev} timeout -s INT -k 60 600 python3 $R/new/scripts/evidence/k598/bytes_cell.py $R/$t
  grep -E '^(READBACK|n[123]:)' $R/cell-$t-$tr.log
  grep '^FRAG' $R/cell-$t-$tr.log > $R/frag-$t-$tr.txt
done; done
for tr in rdma tcp; do echo "frag $tr: $(wc -l < $R/frag-new-$tr.txt) files, $(cmp -s $R/frag-base-$tr.txt $R/frag-new-$tr.txt && echo EQUAL || echo DIFFER) sizes $(cut -d' ' -f2 $R/frag-new-$tr.txt | sort -u | tr '\n' ' ')"; done
# The listed tests of common/rdma, server/handler and server/store.
( cd $R/new && for s in common/rdma server/handler server/store; do python3 scripts/tests_for.py $s; done | sort -u > $R/cmds )
bins=$(cd $R/new && make -s --eval='x: ; @echo $(TEST_SPECIAL_BINS)' x)
step build-units build new $(grep -o '^\./tests/[^ ]*' $R/cmds | sed 's|^\./||' | sort -u) $bins
i=0; while read -r cmd <&3; do [ -n "$cmd" ] || continue; i=$((i+1))
  step u$i sh -c "cd $R/new && echo '$cmd' && timeout -s INT -k 60 900 $cmd"
  echo "  u$i is: $cmd"
done 3< $R/cmds
# 1.0.1's stores taken over by the repaired build.
build old all tests/faults/efsd > $R/build-old.log 2>&1 || echo "old build FAIL"
step take-over timeout -s INT -k 60 900 python3 $R/new/scripts/evidence/k102-take-over/cell.py $R 2
grep -E 'CELL|NOTRUN|1\.0\.2 read' $R/take-over.log | cut -c1-200
# The sanitizer entries of the changed files.
A="reclaim reclaim_inode_proof reclaim_segment_proof put_sync_commit_roots k36_recovery k36_segment_recovery store_durability rdma_handler_alignment"
T="$A k423_burst_space waiter_cut_rdma"
step asan sh -c "cd $R/new && EFS_SAN_LOGDIR=$R/san-asan EFS_SAN_ONLY='$A' bash tests/sanitizer_check.sh asan"
step tsan sh -c "cd $R/new && EFS_SAN_LOGDIR=$R/san-tsan EFS_SAN_ONLY='$T' bash tests/sanitizer_check.sh tsan"
grep -E '^(FAIL|NOTRUN)|VERDICT' $R/asan.log $R/tsan.log | cut -c1-200
for s in address,undefined thread; do
  step rmsg-$s sh -c "cd $R/new && gcc -std=c99 -O1 -g -fsanitize=$s -fno-sanitize-recover=all -Iinclude tests/test_rdma_message.c src/common/rdma_message.c -pthread -o $R/rmsg-$s && $R/rmsg-$s"
done
# The same mounted cell with daemon and client built with ASan and the alignment check: handler and store on real PUTs.
tree san $sha
step build-san build san CC="gcc -fsanitize=address,alignment -fno-sanitize-recover=alignment" all tests/faults/efsd
for tr in rdma tcp; do
  if [ $tr = rdma ]; then dev=mlx5_0; else dev=; fi
  step cell-san-$tr env EFS_TRANSPORT=$tr ${dev:+EFS_RDMA_DEV=$dev} ASAN_OPTIONS=detect_leaks=0 timeout -s INT -k 60 900 python3 $R/new/scripts/evidence/k598/bytes_cell.py $R/san
  grep -E '^(READBACK|n[123]:)' $R/cell-san-$tr.log
  echo "cell-san-$tr reports: $(grep -cE 'runtime error:|ERROR: AddressSanitizer' $R/cell-san-$tr.log)"
done
echo "mounts left: $(grep -c -- "$EFS_MOUNT_ROOT" /proc/mounts)"; echo done $(date)
