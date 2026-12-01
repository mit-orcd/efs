#!/bin/bash
# K218 piece B measurement, as run on fcstor008: the one-loop table, the name operations, perf, then 30 minute floors,
# trees in turn. Same run directory and prerequisites as final.sh, which must have run first (final/tree = the head,
# dev/tree = devel); also pre/ (devel before the first fix) and oldb/ (devel plus piece B without the refusal, to price
# the refusal), each with patch.gz and tree.list.
#   [R=dir] bash pieceb_measure.sh <pre commit> <oldb commit> [table names perf floors]
R=${R:-/tmp/efs-k218-b2}; O=$R/measure; PRE=$1 OLDB=$2; shift 2; PARTS=${*:-table names perf floors}; mkdir -p $O $R/tmp
S=$R/final/tree/scripts/evidence/k218
export EFS_FUSE_PREFIX=$HOME/efs-deps/libfuse LD_LIBRARY_PATH=$HOME/efs-deps/libfuse/lib64
export EFS_K205_PORTS=19800-19899 EFS_EVIDENCE_PORTS=19800-19899 EFS_TRANSPORT=tcp EFS_RUN_RM="$HOME/bin/edelete --force --delete"
for t in pre oldb; do
  T=$R/$t/tree c=$PRE; [ $t = oldb ] && c=$OLDB
  if [ ! -x $T/efsd ] || [ ! -x $T/tests/faults/efsd ]; then
    mkdir -p $T && tar -xzf $HOME/efs-base-6ede10a1e.tar.gz -C $T
    (cd $T && gunzip -c ../patch.gz | git apply --whitespace=nowarn -) || { echo CHAIN-STOP apply $t; exit 1; }
    bad=0; while read -r want f; do [ "$(cd $T && git hash-object --no-filters "$f" 2>/dev/null)" = "$want" ] || bad=$((bad+1)); done < $R/$t/tree.list
    echo "TREE $t $c checked=$(wc -l < $R/$t/tree.list) bad=$bad"; [ $bad = 0 ] || { echo CHAIN-STOP tree; exit 1; }
    (cd $T && make -j20 EFS_GIT_ID=$c all tests/faults/efsd > $O/build-$t.log 2>&1) || { echo CHAIN-STOP build $t; exit 1; }
  fi
done
sha256sum $R/pre/tree/efsd $R/dev/tree/efsd $R/oldb/tree/efsd $R/final/tree/efsd
load() { cut -d' ' -f1 /proc/loadavg; }
run() { # tree seconds cells tag
  TMPDIR=$R/tmp timeout -k 30 1200 python3 -u $S/ops.py $R/$1/tree $2 $3 > $O/$4.out 2>&1
  echo "RUN $4 tree=$1 secs=$2 rc=$? load=$(load) $(grep '^K205 rates' $O/$4.out)"
}
for p in $PARTS; do case $p in
table)
  for spec in 3:5 10:5 30:5 90:3 300:2; do s=${spec%:*}
    for r in $(seq 1 ${spec#*:}); do for t in pre dev oldb final; do run $t $s utimens:1 table-$t-$s-$r; done; done
  done ;;
names)
  for r in 1 2 3 4 5; do for t in pre dev oldb final; do
    run $t 30 rename:1,create:1,utimens:1,rename-again:1,create-again:1 names-$t-$r
  done; done ;;
perf)
  PROFILE="oldb final" bash $S/decay.sh $R "" "" ;;
floors)
  n=0; for t in pre final pre oldb dev; do n=$((n+1))
    TMPDIR=$R/tmp timeout -k 30 2200 python3 -u $S/long.py $R/$t/tree 1800 > $O/floor-$n-$t.out 2>&1
    rc=$?; echo "FLOOR $n tree=$t rc=$rc load=$(load)"; grep '^LONG' $O/floor-$n-$t.out
  done ;;
esac; echo "PART-DONE $p $(date +%T)"; done
echo MEASURE-DONE
