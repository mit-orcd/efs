#!/bin/sh
# K297 numbers. Usage, from a built tree (make EFS_FUSE_PREFIX= all tests/test_reclaim):
#   TMPDIR=/data1/efs/runs/<run> sh scripts/evidence/k297/bench.sh
# The unit fixture puts its store roots under TMPDIR, so TMPDIR is on the data volume.
set -e
cp scripts/evidence/k297/bench.c tests/k297_bench.c
cmd=$(make -n -W tests/test_reclaim.c EFS_FUSE_PREFIX= tests/test_reclaim |
      grep -- '-o tests/test_reclaim ' |
      sed 's| tests/test_reclaim\.c| tests/k297_bench.c|; s|-o tests/test_reclaim |-o tests/k297_bench |')
sh -c "$cmd"
./tests/k297_bench
rm -f tests/k297_bench tests/k297_bench.c
