#!/bin/bash
# K218: the branch head trial-merged with the newest devel: build, the unit tests that name a changed function, the
# mounted case, two cells, make test.   bash k218-trial.fcstor008.sh <id>
# Run after final.sh in the same run directory, with trial/patch.gz and trial/tree.list prepared as for final/.
# It reads its unit lists from <run dir>/k218-final.fcstor008.sh (a copy of final.sh).
R=/tmp/efs-k218-fixa; T=$R/trial/tree; O=$R/trial/out; ID=$1; mkdir -p $O $T $R/tmp
export EFS_FUSE_PREFIX=$HOME/efs-deps/libfuse LD_LIBRARY_PATH=$HOME/efs-deps/libfuse/lib64
export EFS_K205_PORTS=19800-19899 EFS_EVIDENCE_PORTS=19800-19899 EFS_TRANSPORT=tcp EFS_RUN_RM="$HOME/bin/edelete --force --delete"
tar -xzf $HOME/efs-base-6ede10a1e.tar.gz -C $T && cd $T && gunzip -c ../patch.gz | git apply --whitespace=nowarn - || { echo CHAIN-STOP apply; exit 1; }
bad=0; while read -r want f; do [ "$(git hash-object --no-filters "$f" 2>/dev/null)" = "$want" ] || { echo "DIFF $f"; bad=$((bad+1)); }; done < ../tree.list
echo "TREE trial $ID checked=$(wc -l < ../tree.list) bad=$bad"; [ $bad = 0 ] || exit 1
make -j20 EFS_GIT_ID=$ID all efsd libefs.a tests/faults/efsd > $O/build.log 2>&1; rc=$?; echo "BUILD rc=$rc warnings=$(grep -c 'warning:' $O/build.log)"; [ $rc = 0 ] || { echo CHAIN-STOP build; exit 1; }
for t in $(sed -n '/^for t in mkdir_alloc/,/; do$/p' $R/k218-final.fcstor008.sh | sed 's/^for t in //; s/; do$//; s/\\//g') test_k150_reader_guard; do
  TMPDIR=$R/tmp timeout -k 10 600 $R/nonet python3 tests/$t.py > $O/unit-$t.log 2>&1; rc=$?; [ $rc = 0 ] || echo "UNIT $t rc=$rc"; echo $t >> $O/py.done
done
for t in $(sed -n '/^for t in test_append_cleanup/,/; do$/p' $R/k218-final.fcstor008.sh | sed 's/^for t in //; s/; do$//; s/\\//g'); do
  make -s EFS_GIT_ID=$ID tests/$t > $O/unit-$t.log 2>&1 && TMPDIR=$R/tmp timeout -k 10 900 $R/nonet ./tests/$t >> $O/unit-$t.log 2>&1; rc=$?; [ $rc = 0 ] || echo "UNIT $t rc=$rc"; echo $t >> $O/c.done
done
echo "UNITS py=$(wc -l < $O/py.done) c=$(wc -l < $O/c.done) done"
TMPDIR=$R/tmp timeout -k 10 300 $R/nonet python3 scripts/reviews/k05_mtime_fence_capture.py > $O/k05.log 2>&1; echo "K05 rc=$?"
for r in 1 2 3; do TMPDIR=$R/tmp timeout -k 30 400 python3 -u tests/test_k218_utimens_concurrent.py < /dev/null > $O/mounted-$r.log 2>&1; echo "MOUNTED $r rc=$? $(grep -h '^K218\|Error' $O/mounted-$r.log | cut -c1-200 | tr '\n' ' ')"; done
for c in utimens:8 mix-utimens-append:8; do TMPDIR=$R/tmp sh scripts/evidence/k218/run_cell.sh $T scripts/evidence/k218/ops.py $O/$(echo $c | tr : -) 1 $c | sed "s/^/CELL $c /"; done
TMPDIR=$R/tmp timeout -k 30 3600 $R/nonet make -i EFS_GIT_ID=$ID test > $O/make-test.log 2>&1; echo "MAKETEST rc=$? ignored=$(grep -c '(ignored)' $O/make-test.log)"
grep -o '^make.*: \[Makefile:[0-9]*: [^]]*\] .*(ignored)' $O/make-test.log | sed 's/.*Makefile:\([0-9]*\):.*/\1/' | while read -r l; do
  cmd=$(sed -n "${l}p" Makefile | sed 's/^[[:space:]@-]*//')
  case $cmd in
    *k38_swept*|*k190_swept*) TMPDIR=$R/tmp timeout -k 30 900 python3 scripts/evidence/k185/gate_ports.py ${cmd#python3 } < /dev/null > $O/netns-$l.log 2>&1; echo "HOSTRUN Makefile:$l rc=$? $cmd" ;;
    *) TMPDIR=$R/tmp timeout -k 30 900 unshare -rn sh -c "ip link set lo up && $cmd" < /dev/null > $O/netns-$l.log 2>&1; echo "NETNS Makefile:$l rc=$? $cmd" ;;
  esac
done
echo TRIAL-DONE
