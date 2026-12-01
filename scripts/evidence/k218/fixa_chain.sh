#!/bin/bash
# K218 Fix A, before and after, on one host. $R holds base/tree (the devel head) and fix/tree (the branch head), each
# also with this directory and tests/test_k218_utimens_concurrent.py. Phases: build; Linux-only unit tests and one
# mutant; cells, base and fix in turn; the mounted test; full checks. Unit tests and sanitizers run under nonet (no
# IPv4/IPv6 socket), cells and mounted tests on ports 19800 to 19899. fcstor paths: libfuse and edelete under $HOME.
#   bash fixa_chain.sh <base commit> <fix commit> [run directory]
R=${3:-/tmp/efs-k218-fixa}; B=$R/base/tree; F=$R/fix/tree; O=$R/out; BASE=$1 FIX=$2
export EFS_FUSE_PREFIX=$HOME/efs-deps/libfuse LD_LIBRARY_PATH=$HOME/efs-deps/libfuse/lib64
export EFS_K205_PORTS=19800-19899 EFS_EVIDENCE_PORTS=19800-19899 EFS_TRANSPORT=tcp
export EFS_RUN_RM="$HOME/bin/edelete --force --delete"
mkdir -p $O $R/tmp
state() { echo "STATE $(date +%T) load=$(cut -d' ' -f1 /proc/loadavg) efsd+fuse=$(pgrep -u erbmi1 -c 'efsd|efs-fuse')"; }
nn() { $R/nonet "$@"; }
date; echo "BASE $BASE FIX $FIX"; gcc --version | head -1; uname -r; nproc; state
for t in base fix; do
  c=$BASE; [ $t = fix ] && c=$FIX
  (cd $R/$t/tree && make -j20 EFS_GIT_ID=$c all efsd libefs.a tests/faults/efsd > $O/build-$t.log 2>&1); rc=$?
  echo "BUILD $t rc=$rc warnings=$(grep -c 'warning:' $O/build-$t.log)"; [ $rc = 0 ] || { echo CHAIN-STOP build; exit 1; }
  sha256sum $R/$t/tree/efsd $R/$t/tree/efs-fuse $R/$t/tree/efs-mgmt
done
gcc -O2 -Wall -Wextra -Werror -o $R/nonet $F/scripts/evidence/k171/nonet.c || { echo CHAIN-STOP nonet; exit 1; }
nn python3 -c 'import socket; socket.socket(socket.AF_INET)' 2>/dev/null && { echo CHAIN-STOP nonet-open; exit 1; }
cd $F || exit 1
bad=0
for t in test_txn_batch_apply test_submit_unknown_tag test_txn_decision_sweep test_alloc_value_guard mkdir_alloc_claim_gate \
         test_put_drain test_txn_stack_frames test_u4_utimens_receipt test_append_owner_guard test_mtime_prepare_batch \
         test_host_read_deadline test_read_retry_budget test_u4_setattr_receipt test_u4_hold_receipt; do
  TMPDIR=$R/tmp timeout -k 10 600 $R/nonet python3 tests/$t.py > $O/unit-$t.log 2>&1; rc=$?
  echo "UNIT $t rc=$rc $(tail -1 $O/unit-$t.log | cut -c1-150)"; [ $rc = 0 ] || bad=1
done
for t in test_txn test_mtime_barrier test_session_owned_capture test_meta_apply; do
  make -s EFS_GIT_ID=$FIX tests/$t > $O/unit-$t.log 2>&1 && TMPDIR=$R/tmp timeout -k 10 900 $R/nonet ./tests/$t >> $O/unit-$t.log 2>&1; rc=$?
  echo "UNIT $t rc=$rc $(tail -1 $O/unit-$t.log | cut -c1-150)"; [ $rc = 0 ] || bad=1
done
TMPDIR=$R/tmp timeout -k 10 600 $R/nonet python3 scripts/evidence/k218/mutants.py host-not-resendable > $O/mutants-host.log 2>&1
rc=$?; cat $O/mutants-host.log; echo "MUTANTS-HOST rc=$rc"; [ $rc = 0 ] || bad=1
[ $bad = 0 ] || { echo CHAIN-STOP units; exit 1; }
cell() { # tree-name cell round
  t=$R/$1/tree; d=$O/$(echo "$2" | tr : -)/$1-$3
  state
  TMPDIR=$R/tmp sh $t/scripts/evidence/k218/run_cell.sh $t $t/scripts/evidence/k218/ops.py $d 1 $2 | sed "s/^/CELL $2 $1 round=$3 /"
  echo "  admission-busy=$(cat $d/1/mnt*.log 2>/dev/null | grep -c 'opid-admission: BUSY') $1 $2 $3"
}
for r in 1 2 3 4 5; do for c in mix-utimens-append:8 mix-utimens-chmod:8 mix-utimens-truncate:8; do cell base $c $r; cell fix $c $r; done; done
for r in 1 2 3 4 5 6 7 8 9 10; do cell base utimens:8 $r; cell fix utimens:8 $r; done
for c in utimens:1 chmod:8 chown:8 truncate:8 append:8 utimens-one:8 utimens-one-2m:8; do cell base $c 1; cell fix $c 1; done
echo CELLS-DONE
mounted() { # tree-name label ports
  s=$(date +%s%N)
  TMPDIR=$R/tmp EFS_EVIDENCE_PORTS=$3 timeout -k 30 400 python3 -u $R/$1/tree/tests/test_k218_utimens_concurrent.py < /dev/null > $O/mounted-$1-$2.log 2>&1
  rc=$?
  echo "MOUNTED $1 $2 rc=$rc wall_ms=$(( ($(date +%s%N) - s) / 1000000 )) $(grep -h '^K218\|Error' $O/mounted-$1-$2.log | cut -c1-260 | tr '\n' ' ')"
}
for r in 1 2 3 4 5 6 7 8 9 10; do state; mounted base alone$r 19800-19899; mounted fix alone$r 19800-19899; done
for r in 1 2 3; do
  state
  mounted fix four$r-a 19800-19824 & mounted fix four$r-b 19825-19849 & mounted fix four$r-c 19850-19874 & mounted fix four$r-d 19875-19899 & wait
  state
done
echo MOUNTED-DONE
cd $F || exit 1
python3 tests/test_make_test_recipe.py > $O/recipe.log 2>&1; echo "RECIPE rc=$? $(tail -1 $O/recipe.log)"
python3 scripts/gen_settings.py --check > $O/settings.log 2>&1; echo "SETTINGS rc=$? $(tail -1 $O/settings.log)"
state
TMPDIR=$R/tmp timeout -k 30 3600 $R/nonet make -i EFS_GIT_ID=$FIX test > $O/make-test.log 2>&1; echo "MAKETEST rc=$? ignored=$(grep -c '(ignored)' $O/make-test.log)"
grep '(ignored)' $O/make-test.log
for m in tsan asan; do
  state
  TMPDIR=$R/tmp EFS_SAN_LOGDIR=$O/$m EFS_SAN_JOBS=20 timeout -k 30 5400 $R/nonet bash tests/sanitizer_check.sh $m > $O/$m.log 2>&1
  echo "SAN $m rc=$? $(tail -1 $O/$m.log)"; grep '^FAIL' $O/$m.log
done
state; date; echo FIXA-DONE
