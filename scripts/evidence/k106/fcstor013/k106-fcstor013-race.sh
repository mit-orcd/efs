#!/bin/bash
# k106-fcstor013-race.sh <root> <tree> <rounds> [mode]: rounds of 8 copies of tests/test_k114_read_sites_live.py <mode> (default mkdir)
# at once, each with its own port range and TMPDIR, in <root>/<tree>/tree. Prints pass and fail counts; a failing copy's output
# is kept in <root>/race-<tree>/fail-<round>-<copy>.log. The trees dev and fix of the K106 test-race page differ in tests only.
R=$1 T=$2 N=$3 M=${4:-mkdir}; D=$R/race-$T; mkdir -p $D $R/tmp
cd $R/$T/tree || exit 2
export EFS_FUSE_PREFIX=$R/$T/fuse2 LD_LIBRARY_PATH=$R/$T/fuse2/lib EFS_EVIDENCE_REUSE=1
pass=0 fail=0
for r in $(seq $N); do
  for i in 0 1 2 3 4 5 6 7; do
    mkdir -p $R/tmp/$T-$i
    ( lo=$((20100 + i * 100)); EFS_EVIDENCE_PORTS=$lo-$((lo + 99)) TMPDIR=$R/tmp/$T-$i timeout 300 python3 tests/test_k114_read_sites_live.py $M > $D/c$i.log 2>&1; echo $? > $D/c$i.rc ) &
  done
  wait
  for i in 0 1 2 3 4 5 6 7; do
    if [ "$(cat $D/c$i.rc)" = 0 ]; then pass=$((pass+1)); else fail=$((fail+1)); cp $D/c$i.log $D/fail-$r-$i.log; fi
  done
  echo "round $r pass=$pass fail=$fail $(date -u +%T)"
done
echo "RACE-DONE tree=$T mode=$M runs=$((pass+fail)) pass=$pass fail=$fail"
