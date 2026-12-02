#!/bin/bash
# K218: checks on piece B merged with devel, on one host. R holds final/ (merged head) and dev/ (devel), each with
# patch.gz (git diff --binary --diff-filter=d 6ede10a1e <commit> -- . ':(exclude)graphify-out') and tree.list (git ls-tree -r
# <commit> -- src include tests scripts docs Makefile); ~/efs-base-6ede10a1e.tar.gz. Builds both, runs make test (no-socket
# wrapper, refused commands again in a private network namespace), both sanitizer lists (refused entries again in a
# namespace), the two live tests of make test, the mounted utimens test with 24 processes on both, and one 60 s
# utimens x1 cell on both.
#   R=dir bash merged.sh <head> <devel>
R=${R:?}; F=$R/final/tree; D=$R/dev/tree; O=$R/final/out; HEAD_=$1 DEV=$2
mkdir -p $O $R/tmp
export EFS_FUSE_PREFIX=$HOME/efs-deps/libfuse LD_LIBRARY_PATH=$HOME/efs-deps/libfuse/lib64
export EFS_K205_PORTS=19800-19899 EFS_EVIDENCE_PORTS=19800-19899 EFS_TRANSPORT=tcp EFS_RUN_RM="$HOME/bin/edelete --force --delete"
state() { echo "STATE $(date +%T) load=$(cut -d' ' -f1 /proc/loadavg) efsd+fuse=$(pgrep -u erbmi1 -c 'efsd|efs-fuse')"; }
for t in final dev; do
  c=$HEAD_; [ $t = dev ] && c=$DEV
  T=$R/$t/tree
  [ -d $T ] || { mkdir -p $T && tar -xzf $HOME/efs-base-6ede10a1e.tar.gz -C $T; }
  (cd $T && gunzip -c ../patch.gz | git apply --whitespace=nowarn -) || { echo CHAIN-STOP apply $t; exit 1; }
  bad=0; while read -r want f; do [ "$(cd $T && git hash-object --no-filters "$f" 2>/dev/null)" = "$want" ] || { echo "DIFF $t $f"; bad=$((bad+1)); }; done < $R/$t/tree.list
  echo "TREE $t $c checked=$(wc -l < $R/$t/tree.list) bad=$bad"; [ $bad = 0 ] || { echo CHAIN-STOP tree; exit 1; }
  extra=; [ $t = final ] && extra="efsd libefs.a"
  (cd $T && make -j20 EFS_GIT_ID=$c all $extra tests/faults/efsd > $O/build-$t.log 2>&1); rc=$?
  echo "BUILD $t rc=$rc warnings=$(grep -c 'warning:' $O/build-$t.log)"; [ $rc = 0 ] || { echo CHAIN-STOP build; exit 1; }
  sha256sum $T/efsd $T/efs-fuse $T/efs-mgmt
done
[ -x $R/nonet ] || cc -O2 -o $R/nonet $F/scripts/evidence/k171/nonet.c || { echo CHAIN-STOP nonet-build; exit 1; }
cd $F
(make -j16 EFS_GIT_ID=$HEAD_ all > $O/make-all.log 2>&1); echo "MAKEALL rc=$?"
(make -j16 EFS_GIT_ID=$HEAD_ efsd > $O/make-efsd.log 2>&1); echo "MAKEEFSD rc=$?"
python3 tests/test_make_test_recipe.py > $O/recipe.log 2>&1; echo "RECIPE rc=$? $(tail -1 $O/recipe.log)"
python3 scripts/gen_settings.py --check > $O/settings.log 2>&1; echo "SETTINGS rc=$? $(tail -1 $O/settings.log)"
TMPDIR=$R/tmp timeout -k 30 3600 $R/nonet make -i EFS_GIT_ID=$HEAD_ test > $O/make-test.log 2>&1; echo "MAKETEST rc=$? ignored=$(grep -c '(ignored)' $O/make-test.log)"
grep -o '^make.*: \[Makefile:[0-9]*: [^]]*\] .*(ignored)' $O/make-test.log | sed 's/.*Makefile:\([0-9]*\):.*/\1/' | while read -r l; do
  cmd=$(sed -n "${l}p" Makefile | sed 's/^[[:space:]@-]*//')
  TMPDIR=$R/tmp timeout -k 30 900 unshare -rn sh -c "ip link set lo up && $cmd" < /dev/null > $O/netns-$l.log 2>&1
  echo "NETNS Makefile:$l rc=$? $cmd :: $(tail -1 $O/netns-$l.log | cut -c1-120)"
done
echo MAKETEST-DONE
for m in tsan asan; do
  state
  TMPDIR=$R/tmp EFS_SAN_LOGDIR=$O/$m EFS_SAN_JOBS=20 timeout -k 30 5400 $R/nonet bash tests/sanitizer_check.sh $m > $O/$m.log 2>&1
  echo "SAN $m rc=$? $(tail -1 $O/$m.log)"; grep '^FAIL' $O/$m.log
done
R=$R bash $F/scripts/evidence/k218/sanrerun.sh
for t in tests/test_k38_swept_hint_live.py tests/test_k190_swept_base_live.py; do
  l=$O/live-$(basename $t .py).log
  TMPDIR=$R/tmp timeout -k 30 900 python3 scripts/evidence/k185/gate_ports.py $t < /dev/null > $l 2>&1; echo "LIVE $t rc=$? $(tail -1 $l | cut -c1-160)"
done
for tree in final dev; do
  T=$R/$tree/tree; cd $T
  sed -e 's/^PROCESSES, SECONDS, BASE = 8,/PROCESSES, SECONDS, BASE = 24,/' \
      -e "s/^    shutil.rmtree(work, ignore_errors=True)\$/    print('KEPT', work, flush=True)/" tests/test_k218_utimens_concurrent.py > tests/k218_24.py
  TMPDIR=$R/tmp timeout -k 30 400 python3 -u tests/k218_24.py < /dev/null > $O/mounted24-$tree.log 2>&1; rc=$?
  w=$(sed -n 's/^KEPT //p' $O/mounted24-$tree.log)
  echo "MOUNTED24 $tree rc=$rc $(grep -h '^K218\|Error' $O/mounted24-$tree.log | tr '\n' ' ')"
  [ -d "$w" ] && echo "MOUNTED24 $tree admission-busy=$(grep -rh 'opid-admission: BUSY' $w 2>/dev/null | wc -l) retry-stop=$(grep -rh 'retry-stop' $w 2>/dev/null | wc -l)" && ~/bin/edelete --force --delete $w > /dev/null
  rm -f tests/k218_24.py
done
for r in 1 2; do for tree in dev final; do
  TMPDIR=$R/tmp timeout -k 30 900 python3 -u $F/scripts/evidence/k218/ops.py $R/$tree/tree 60 utimens:1 > $O/cell60-$tree-$r.out 2>&1
  echo "CELL60 $tree round=$r rc=$? load=$(cut -d' ' -f1 /proc/loadavg) $(grep '^K205 rates' $O/cell60-$tree-$r.out)"
done; done
# Where the cost of the refusal is: a copy of the head that prints a line at each BUSY of the receipt checks
# (busycount.py), one 300 s utimens x1 cell; the count says how often the refusal or the 66th-entry bound answered.
C=$R/cnt; cp -a $F $C && python3 $F/scripts/evidence/k218/busycount.py $C
(cd $C && make -j20 EFS_GIT_ID=cnt efsd efs-fuse efs-mgmt tests/faults/efsd > $O/build-cnt.log 2>&1); echo "BUILD cnt rc=$?"
mkdir -p $R/cnt-tmp
TMPDIR=$R/cnt-tmp EFS_K205_KEEP=1 timeout -k 30 900 python3 -u $F/scripts/evidence/k218/ops.py $C 300 utimens:1 < /dev/null > $O/cell300-cnt.out 2>&1
echo "CELL300 cnt rc=$? $(grep '^K205 rates' $O/cell300-cnt.out)"
for w in $R/cnt-tmp/efs-k205r-*; do
  [ -d "$w" ] || continue
  echo "COUNT check-busy=$(grep -rh 'K218-COUNT check' $w | wc -l) prepare66-busy=$(grep -rh 'K218-COUNT prepare66' $w | wc -l) retry-stop=$(grep -rh 'retry-stop' $w | wc -l) admission-busy=$(grep -rh 'opid-admission: BUSY' $w | wc -l)"
  ~/bin/edelete --force --delete $w > /dev/null
done
echo "STATE efsd+fuse=$(pgrep -u erbmi1 -c 'efsd|efs-fuse') mounts=$(grep -c efs-k218 /proc/mounts)"
echo MERGED-DONE
