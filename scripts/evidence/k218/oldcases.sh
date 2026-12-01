#!/bin/sh
# K218: each late-fold case of tests/test_mtime_barrier.c alone against opid.c without the covered-result line.
# From the root of a throwaway copy of the tree on Linux (it stays mutated): sh scripts/evidence/k218/oldcases.sh
line='if (id->seq <= w->highest_contiguous_seq \&\& !cache_find(w, id->seq, NULL))'
sed -i "s/$line/if (0)/" src/sim/opid.c
grep -q 'if (0)' src/sim/opid.c || { echo "line not found"; exit 1; }
cp tests/test_mtime_barrier.c tests/test_mtime_barrier.c.orig
for c in 'late_fold(ONE_BY_ONE)' 'late_fold(BOTH_CHECK)' 'late_fold(LOG_WRITER)' 'acknowledged_create()' 'window_histories()'; do
  sed "s/^int main(void){.*/int main(void){$c;puts(\"CASE PASS\");}/" tests/test_mtime_barrier.c.orig > tests/test_mtime_barrier.c
  make -s -B -j"$(nproc)" tests/test_mtime_barrier > case-build.log 2>&1 || { echo "OLD $c BUILD-FAIL"; continue; }
  unshare -rn ./tests/test_mtime_barrier > case.log 2>&1
  echo "OLD $c rc=$? $(grep -m1 -i 'assert\|PASS' case.log | cut -c1-200)"
done
mv tests/test_mtime_barrier.c.orig tests/test_mtime_barrier.c
