#!/bin/bash
# K218: the two checks fixed after the unit run, then each sanitizer entry the no-socket wrapper refused, again in a
# private user, network and mount namespace (loopback only, slave propagation).
# Run after final.sh, same run directory.
R=${R:-/tmp/efs-k218-fixa}; F=$R/final/tree; O=$R/final/out
export EFS_FUSE_PREFIX=$HOME/efs-deps/libfuse LD_LIBRARY_PATH=$HOME/efs-deps/libfuse/lib64 EFS_TRANSPORT=tcp
cd $F || exit 1
for t in tests/test_k150_reader_guard.py scripts/reviews/k05_mtime_fence_capture.py; do
  TMPDIR=$R/tmp timeout -k 10 300 $R/nonet python3 $t > $O/fixed-$(basename $t .py).log 2>&1; echo "FIXED $t rc=$? $(tail -1 $O/fixed-$(basename $t .py).log)"
done
for m in tsan asan; do
  only=$(sed -n 's/^FAIL \([a-z0-9_]*\):.*/\1/p' $O/$m.log | tr '\n' ' ')
  echo "ONLY $m $only"
  TMPDIR=$R/tmp EFS_SAN_ONLY="$only" EFS_SAN_LOGDIR=$O/$m-ns EFS_SAN_JOBS=20 timeout -k 30 2400 \
    unshare -rnm --propagation slave sh -c "ip link set lo up && exec bash tests/sanitizer_check.sh $m" < /dev/null > $O/$m-ns.log 2>&1
  echo "SANNS $m rc=$? $(tail -1 $O/$m-ns.log)"; grep '^FAIL\|NOTRUN\|^SKIP' $O/$m-ns.log
done
echo RERUN-DONE
