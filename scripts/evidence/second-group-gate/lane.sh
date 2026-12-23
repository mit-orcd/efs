#!/bin/bash
# Second-group joint gate: lane.sh test|san   (head dce4e254f, base afccb6613)
L=$1; R=$HOME/orcd/scratch/efs/dce4e254f-second
export EFS_STORE_ROOT=/data1/04/dce4e254f-second/$L TMPDIR=/tmp/efs/mounts/dce4e254f-second-$L
mountpoint -q /data1/04 2>/dev/null || grep -q ' /data1/04 ' /proc/mounts || { echo "no /data1/04 volume"; echo ALLDONE; exit 1; }
mkdir -p $EFS_STORE_ROOT $TMPDIR $R/logs/$L || { echo ALLDONE; exit 1; }
stamp() { echo "$(date +%F_%T) host=$(hostname -s) tree=$1 commit=$(cat $R/$1/.commit) cc=$(gcc -dumpfullversion) $(grep -m1 '^CFLAGS' $R/$1/Makefile) EFS_TEST_JOBS=${EFS_TEST_JOBS:-unset} load=$(cut -d' ' -f1-3 /proc/loadavg)"; }
if [ $L = test ]; then
  export EFS_TEST_JOBS=8
  for r in 1 2; do for t in base-test head-test; do
    stamp $t; (cd $R/$t && make -i test > $R/logs/test/$t-r$r.log 2>&1); echo "done $t r$r rc=$? $(date +%T)"
  done; done
  for r in 1 2; do python3 $R/head-test/scripts/test_compare.py $R/logs/test/base-test-r$r.log $R/logs/test/head-test-r$r.log > $R/logs/test/compare-r$r.txt 2>&1; echo "compare r$r rc=$?"; done
else
  export EFS_SAN_JOBS=16
  for m in tsan asan; do
    stamp head-san
    (cd $R/head-san && EFS_SAN_LOGDIR=$EFS_STORE_ROOT/$m make $m-check > $R/logs/san/$m.log 2>&1); echo "$m rc=$? $(date +%T)"
    grep -E '^(FAIL|NOTRUN|VERDICT)' $R/logs/san/$m.log
  done
fi
echo ALLDONE
