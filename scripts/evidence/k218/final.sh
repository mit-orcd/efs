#!/bin/bash
# K218 hand-over checks, as run on fcstor008. Prerequisites: R=/tmp/efs-k218-fixa holds, for final/ (the branch head)
# and dev/ (devel), patch.gz (git diff --binary 6ede10a1e <commit>, without graphify-out) and tree.list (git ls-tree -r
# <commit> -- src include tests scripts docs Makefile, columns blob and path); ~/efs-base-6ede10a1e.tar.gz; R/nonet
# built from scripts/evidence/k171/nonet.c if absent. Sockets are open only to the cluster runs; unit lists run under
# nonet. R sets another run directory (default the fa9d72839 one).
#   [R=dir] bash final.sh <head> <devel>
R=${R:-/tmp/efs-k218-fixa}; F=$R/final/tree; D=$R/dev/tree; O=$R/final/out; HEAD_=$1 DEV=$2
mkdir -p $O $R/tmp
export EFS_FUSE_PREFIX=$HOME/efs-deps/libfuse LD_LIBRARY_PATH=$HOME/efs-deps/libfuse/lib64
export EFS_K205_PORTS=19800-19899 EFS_EVIDENCE_PORTS=19800-19899 EFS_TRANSPORT=tcp EFS_RUN_RM="$HOME/bin/edelete --force --delete"
nn() { $R/nonet "$@"; }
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
cp -a $F $R/final/late; cp -a $D $R/dev/late; cp -a $F $R/final/mut; cp -a $D $R/dev/red
[ -x $R/nonet ] || cc -O2 -o $R/nonet $F/scripts/evidence/k171/nonet.c || { echo CHAIN-STOP nonet-build; exit 1; }
nn python3 -c 'import socket; socket.socket(socket.AF_INET)' 2>/dev/null && { echo CHAIN-STOP nonet-open; exit 1; }
cd $F
for t in mkdir_alloc_claim_gate test_alloc_value_guard test_append_owner_guard test_host_read_deadline test_k138_replay \
         test_k161_retained_create_parent test_mtime_prepare_batch test_namespace_receipt_pending test_put_drain \
         test_read_retry_budget test_retained_create_authority test_submit_unknown_tag test_truncate_read_reuse \
         test_txn_batch_apply test_txn_decision_sweep test_txn_stack_frames test_u4_setattr_receipt \
         test_u4_utimens_receipt test_u4_xattr_receipt test_u4_hold_receipt test_k136_parent_lifetime \
         test_k150_reader_guard test_k136_digest_kinds test_kv_kind_unique test_pending_create_command \
         test_txn_parts_bounds; do
  TMPDIR=$R/tmp timeout -k 10 600 $R/nonet python3 tests/$t.py > $O/unit-$t.log 2>&1
  echo "UNIT $t rc=$? $(tail -1 $O/unit-$t.log | cut -c1-120)"
done
for t in test_append_cleanup test_k211_pin_claim test_lane_bootstrap_recovery test_meta_apply test_mtime_barrier \
         test_namespace_session test_pub_stage test_session test_sim test_session_fence_guard test_session_owned_capture test_txn test_txn_retire \
         test_txn_resolve_faults test_membership test_kv_snap_import; do
  make -s EFS_GIT_ID=$HEAD_ tests/$t > $O/unit-$t.log 2>&1 && TMPDIR=$R/tmp timeout -k 10 900 $R/nonet ./tests/$t >> $O/unit-$t.log 2>&1
  echo "UNIT $t rc=$? $(tail -1 $O/unit-$t.log | cut -c1-120)"
done
# Piece B's cases against devel's product code: the RED ones must fail there, the SAME ones (the refusal) pass.
cp $F/tests/test_txn.c $F/tests/test_membership.c $R/dev/red/tests/
if make -C $R/dev/red -s -j20 EFS_GIT_ID=red tests/test_txn tests/test_membership > $O/red-build.log 2>&1; then
  for c in test_k218_row_with_record test_k218_record_without_entry test_k218_one_scope test_k218_resolved_walk \
           test_k218_member_change test_k218_dropped_receipt_logged test_opid_pending_bounds test_opid_reduce \
           test_committed_pending_receipt; do
    k=RED; case $c in test_opid_reduce|test_committed_pending_receipt) k=SAME;; esac
    (cd $R/dev/red && TMPDIR=$R/tmp timeout -k 10 600 $R/nonet ./tests/test_txn $c > $O/red-$c.log 2>&1); echo "$k $c rc=$? fails=$(grep -c '^FAIL' $O/red-$c.log) $(grep -m1 'walked\|^FAIL' $O/red-$c.log | cut -c1-150)"
  done
  (cd $R/dev/red && TMPDIR=$R/tmp timeout -k 10 600 $R/nonet ./tests/test_membership > $O/red-membership.log 2>&1); echo "RED test_membership rc=$? $(grep -m1 FAIL $O/red-membership.log | cut -c1-150)"
else echo "RED build failed"; fi
(cd $R/final/mut && TMPDIR=$R/tmp timeout -k 30 1800 $R/nonet python3 scripts/evidence/k218/mutants.py > $O/mutants.log 2>&1); echo "MUTANTS rc=$?"; cut -c1-200 $O/mutants.log
python3 tests/test_make_test_recipe.py > $O/recipe.log 2>&1; echo "RECIPE rc=$? $(tail -1 $O/recipe.log)"
python3 scripts/gen_settings.py --check > $O/settings.log 2>&1; echo "SETTINGS rc=$? $(tail -1 $O/settings.log)"
state; echo UNITS-DONE
mounted() { # dir label
  s=$(date +%s%N)
  TMPDIR=$R/tmp timeout -k 30 400 python3 -u $1/tests/test_k218_utimens_concurrent.py < /dev/null > $O/mounted-$2.log 2>&1; rc=$?
  echo "MOUNTED $2 rc=$rc wall_ms=$(( ($(date +%s%N) - s) / 1000000 )) $(grep -h '^K218\|Error' $O/mounted-$2.log | cut -c1-220 | tr '\n' ' ')"
}
for r in 1 2 3 4 5; do mounted $F final-$r; done
for r in 1 2; do mounted $D dev-$r; done
for t in final dev; do
  L=$R/$t/late
  python3 $F/scripts/evidence/k218/late.py patch $L && (cd $L && make -j20 EFS_GIT_ID=late efs-fuse efs-mgmt tests/faults/efsd > $O/build-late-$t.log 2>&1); echo "BUILD late-$t rc=$?"
  TMPDIR=$R/tmp timeout -k 30 900 python3 -u $F/scripts/evidence/k218/late.py run $L 10 < /dev/null > $O/late-$t.log 2>&1; echo "LATE $t rc=$?"; cat $O/late-$t.log | cut -c1-260
done
state; echo LATE-DONE
cell() { # tree-name cell round
  T=$R/$1/tree; d=$O/$(echo "$2" | tr : -)/$1-$3
  TMPDIR=$R/tmp sh $T/scripts/evidence/k218/run_cell.sh $T $T/scripts/evidence/k218/ops.py $d 1 $2 | sed "s/^/CELL $2 $1 round=$3 /"
  echo "  admission-busy=$(cat $d/1/mnt*.log 2>/dev/null | grep -c 'opid-admission: BUSY') load=$(cut -d' ' -f1 /proc/loadavg) $1 $2 $3"
}
for r in 1 2 3 4 5; do cell dev mix-utimens-append:8 $r; cell final mix-utimens-append:8 $r; cell dev utimens:8 $r; cell final utimens:8 $r; cell dev utimens:1 $r; cell final utimens:1 $r; done
state; echo CELLS-DONE
cd $F
(make -j16 EFS_GIT_ID=$HEAD_ all > $O/make-all.log 2>&1); echo "MAKEALL rc=$?"
(make -j16 EFS_GIT_ID=$HEAD_ efsd > $O/make-efsd.log 2>&1); echo "MAKEEFSD rc=$?"
TMPDIR=$R/tmp timeout -k 30 3600 $R/nonet make -i EFS_GIT_ID=$HEAD_ test > $O/make-test.log 2>&1; echo "MAKETEST rc=$? ignored=$(grep -c '(ignored)' $O/make-test.log)"
# Commands the no-socket wrapper refused: each again in a private network namespace (loopback only).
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
state; date; echo FINAL-DONE
