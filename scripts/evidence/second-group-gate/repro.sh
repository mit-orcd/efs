#!/bin/bash
# The live reproducers of K287/K288 (k285/probe.py), K156 (member_stop_loop.py) and K335 (k208/mounted.py together
# pinned), once each on 2ef293559e62 and afccb6613. K156 runs twice a tree: plain, and with its print-only diag patch.
R=$HOME/orcd/scratch/efs/dce4e254f-second; W=/data1/04/dce4e254f-second/repro; M=/tmp/efs/mounts/dce4e254f-second-repro; L=$R/logs/repro
grep -q ' /data1/04 ' /proc/mounts || { echo "no /data1/04 volume"; echo ALLDONE; exit 1; }
mkdir -p $W $M $L || { echo ALLDONE; exit 1; }
for a in head base; do
  tar=$([ $a = head ] && echo head2 || echo base); c=$([ $a = head ] && cat $R/head2/.commit || cat $R/base-test/.commit)
  for t in $a-repro $a-reprod; do mkdir $R/$t && tar xzf $R/$tar.tar.gz -C $R/$t && echo $c > $R/$t/.commit || { echo ALLDONE; exit 1; }; done
  (cd $R/$a-reprod && patch -p1 < tests/live/y3-not-running-diag-v2.patch > $L/patch-$a.log 2>&1); echo "$a diag patch rc=$?"
  for t in $a-repro $a-reprod; do (cd $R/$t && make -j48 all tests/faults/efsd tests/faults/fullwait-client > $L/build-$t.log 2>&1); r=$?; echo "$(date +%F_%T) host=$(hostname -s) built $t commit=$c rc=$r 'make -j48 all tests/faults/efsd tests/faults/fullwait-client' cc=$(gcc -dumpfullversion)"; done
done
run() { # name tree cmd...
  local n=$1 t=$2; shift 2; mkdir -p $W/$n-$t $M/$n-$t
  (cd $R/$t && EFS_STORE_ROOT=$W/$n-$t TMPDIR=$M/$n-$t timeout 1200 "$@" > $L/$n-$t.log 2>&1); echo "$n $t rc=$? $(date +%T)"
}
for a in head base; do
  run probe $a-repro python3 scripts/evidence/k285/probe.py
  run k156 $a-repro python3 tests/live/member_stop_loop.py
  run k156diag $a-reprod python3 tests/live/member_stop_loop.py
  run k335 $a-repro python3 scripts/evidence/k208/mounted.py together pinned
done
echo ALLDONE
