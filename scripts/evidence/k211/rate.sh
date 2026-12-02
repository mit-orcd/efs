#!/bin/bash
# K211 piece 2: rate.sh [RUNS, 3] alternates tree dev (devel, built, with scripts/evidence/k190/append_beside.py) and src (the commit under test) in T (default /tmp/efs-k211-p2);
# shapes past and below, K211_B_WRITES 1, 4, 16, split leaders; one line per run in T/logs/rate.tsv. Needs a private libfuse in ~/efs-deps/libfuse, ports 19500-19599.
T=${T:-/tmp/efs-k211-p2}; L=$T/logs; F=$HOME/efs-deps/libfuse; D=$F/lib64; [ -d $D ] || D=$F/lib
export EFS_FUSE_PREFIX=$F LD_LIBRARY_PATH=$D PKG_CONFIG_PATH=$D/pkgconfig PYTHONDONTWRITEBYTECODE=1 EFS_EVIDENCE_PORTS=19500-19599 EFS_EVIDENCE_REUSE=1 K204_LEADERS=1,3
for r in $(seq 1 ${1:-3}); do for s in past below; do for n in 1 4 16; do for t in dev src; do
  tmp=$T/tmp/r-$t-$s-$n; rm -rf $tmp; mkdir -p $tmp
  cd $T/$t && K211_B_WRITES=$n TMPDIR=$tmp timeout -k 5 290 python3 scripts/evidence/k190/append_beside.py 60 $s > $L/rate-$t-$s-$n-$r.log 2>&1; rc=$?
  echo "$r $t $s $n rc=$rc $(grep -a 'shape' $L/rate-$t-$s-$n-$r.log | cut -c1-200) $(grep -a 'longest call' $L/rate-$t-$s-$n-$r.log | cut -c1-200)" >> $L/rate.tsv
  for p in /proc/[0-9]*; do x=$(readlink "$p/exe" 2>/dev/null) || continue; case $x in $T/*) kill -9 ${p#/proc/};; esac; done
  awk -v b="$T" 'index($2,b)==1{print $2}' /proc/mounts | while read -r m; do fusermount3 -u -z "$m"; done
  rm -rf $tmp
done; done; done; done
echo RATE DONE >> $L/rate.tsv
