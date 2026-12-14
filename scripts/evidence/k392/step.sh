#!/bin/bash
# K392: one `git bisect run` step: clean build, 3 runs of cell.py; 0 good, 1 bad (EIO), 125 skip (no build, or
# the non-root create is refused at the export root), 255 anything else. WARM=20 is inherited by cell.py.
# R: run dir on the data volume holding cell.py and h/ (tests/ of fa49460a7, the fixed harness). S: the tree.
R=${R:-/data1/efs/runs/k392-bisect}
cd "${S:-/data1/efs/src/k392-bisect}" || exit 255
rev=$(git rev-parse --short=9 HEAD)
git clean -xdfq -e /deps/libfuse
if ! make -j3 efsd efs-fuse efs-mgmt >$R/build-$rev.log 2>&1; then echo "$rev BUILD-FAIL" >>$R/runs.log; exit 125; fi
export TMPDIR=$R/tmp EFS_STORE_ROOT=$R EFS_EVIDENCE_PORTS=21000-21999 EFS_EVIDENCE_REUSE=1
mkdir -p $TMPDIR
for i in 1 2 3; do
  timeout 600 python3 $R/cell.py $PWD $R/h >$R/run-$rev-$i.log 2>&1; rc=$?
  echo "$rev run $i rc=$rc $(grep ^RESULT $R/run-$rev-$i.log)" >>$R/runs.log
  # only an EIO from write() is bad: a traceback also exits 1
  [ $rc = 1 ] && grep -q '^RESULT write/fsync errno=EIO' $R/run-$rev-$i.log && exit 1
  [ $rc = 125 ] && exit 125
  [ $rc = 0 ] || exit 255
done
exit 0
