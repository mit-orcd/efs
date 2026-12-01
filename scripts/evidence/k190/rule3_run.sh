#!/bin/bash
# rule3_run.sh BASE check|exp|beside|above: BASE (/tmp/efs-k190-*) holds merged/, an unpacked source tree. Shared host, ports
# 19700-19799, one of these at a time. check: build merged/ and run the unit list (no IP sockets) and the mounted
# publication tests. exp (after check): copy it to nx/, apply noexempt.py (no open-reservation exemption), build efsd,
# run append_self.py 60 2 three times per tree, order alternating. beside (after exp): append_beside.py, shapes
# beside, below and past, three times per tree. above (after exp): rows_above_size.py 3 append. Logs in BASE/logs. Every step is bounded at 290 s,
# leftovers whose executable or mount is under BASE are removed by exact pid, a kernel error stops the run (rc 99).
R=$(cd "$1" && pwd) || exit 2
case $R in /tmp/efs-k190-*) ;; *) echo "BASE must be /tmp/efs-k190-*, got $R"; exit 2 ;; esac
export PYTHONDONTWRITEBYTECODE=1 EFS_EVIDENCE_PORTS=19700-19799 EFS_EVIDENCE_REUSE=1
mkdir -p "$R/logs" "$R/tmp"

run() { # NAME TREE COMMAND...
    local name=$1 tree=$2 start log rc p x m err; shift 2
    start=$(date +%s); log=$R/logs/$name.log
    [ ! -d "$R/tmp/$name" ] || "$HOME/bin/edelete" --force --delete "$R/tmp/$name" >/dev/null || exit 2
    mkdir -p "$R/tmp/$name"
    (cd "$R/$tree" && TMPDIR=$R/tmp/$name K190_TRACE=$R/logs/$name.trace timeout -k 5 290 "$@") >"$log" 2>&1; rc=$?
    for p in /proc/[0-9]*; do
        x=$(readlink "$p/exe" 2>/dev/null) || continue
        case $x in "$R"/*) echo "SWEEP kill ${p#/proc/} $x"; kill -9 "${p#/proc/}" ;; esac
    done
    awk -v b="$R/" 'index($2,b)==1{print $2}' /proc/mounts | while read -r m; do
        echo "SWEEP umount $m"; fusermount3 -u -z "$m"
    done
    echo "== $name rc=$rc wall=$(($(date +%s) - start))s load=$(cut -d' ' -f1-3 /proc/loadavg)"
    err=$(journalctl -k -p err --since "@$start" --no-pager 2>/dev/null | grep -v '^-- ')
    [ -z "$err" ] || { echo "KERNEL ERRORS, stopping:"; echo "$err" | tail -5; exit 99; }
    return $rc
}

hashes() { (cd "$R/$1" && sha256sum efsd efs-fuse efs-mgmt tests/faults/efsd | cut -c1-16,65-); }

case $2 in
check)
    run build merged make -j16 efsd efs-fuse efs-mgmt libefs.a tests/faults/efsd tests/test_meta_apply \
        tests/test_pub_stage tests/test_k211_pin_claim || { tail -20 "$R/logs/build.log"; exit 3; }
    echo "warnings $(grep -c 'warning:' "$R/logs/build.log")"
    cc -O2 -o "$R/nonet" "$R/merged/scripts/evidence/k171/nonet.c" || exit 3
    hashes merged
    fail=0
    for b in test_meta_apply test_pub_stage test_k211_pin_claim; do
        run $b merged "$R/nonet" ./tests/$b || { fail=1; tail -6 "$R/logs/$b.log" | cut -c1-300; }
    done
    for t in test_k190_cut test_k32_entry_count test_pub_unit_setup test_pub_units test_txn_batch_apply \
        test_txn_stack_frames test_k161_retained_create_parent test_k165_report_wait test_k189_still_local \
        test_k194_report_resolve test_fin_abort_handoff test_txn_recovery_priority test_recovery_pin_owner \
        test_txn_decision_sweep; do
        run $t merged "$R/nonet" python3 tests/$t.py || { fail=1; tail -6 "$R/logs/$t.log" | cut -c1-300; }
    done
    for t in test_k190_size_past_refused test_k190_swept_base_live test_k211_append_beside test_k209_late_prepare \
        test_k207_otrunc_writer test_pub_unit_forward_abort test_k43_coordinator_kill; do
        run $t merged python3 tests/$t.py || { fail=1; tail -6 "$R/logs/$t.log" | cut -c1-300; }
    done
    echo "CHECK DONE fail=$fail"
    exit $fail
    ;;
exp)
    [ ! -e "$R/nx" ] || { echo "$R/nx exists"; exit 2; }
    cp -a "$R/merged" "$R/nx" && python3 "$R/nx/scripts/evidence/k190/noexempt.py" "$R/nx" || exit 3
    run build-nx nx make -j16 efsd || { tail -20 "$R/logs/build-nx.log"; exit 3; }
    hashes merged
    hashes nx
    for i in 1 2 3; do
        trees="merged nx"; [ $i != 2 ] || trees="nx merged"
        for t in $trees; do
            run self-$t-$i $t python3 scripts/evidence/k190/append_self.py 60 2
            grep -a '^append_self\|^  client' "$R/logs/self-$t-$i.log" | cut -c1-420
        done
    done
    echo EXP DONE
    ;;
beside) # after exp: another mount's O_APPEND writer beside a pwrite() writer (K211's shapes), both trees
    for i in 1 2 3; do
        trees="merged nx"; [ $i != 2 ] || trees="nx merged"
        for shape in beside below past; do
            for t in $trees; do
                run $shape-$t-$i $t python3 scripts/evidence/k190/append_beside.py 60 $shape
                grep -a '^append_beside\|^  ' "$R/logs/$shape-$t-$i.log" | cut -c1-420 | head -8
            done
        done
    done
    echo BESIDE DONE
    ;;
above) # after exp: what an extend shows after a dead appender lost a record, both trees
    run build-faults nx make -j16 tests/faults/efsd || { tail -20 "$R/logs/build-faults.log"; exit 3; }
    for t in merged nx; do
        run above-$t $t python3 scripts/evidence/k190/rows_above_size.py 3 append
        cut -c1-420 "$R/logs/above-$t.log"
    done
    echo ABOVE DONE
    ;;
*)
    echo "usage: rule3_run.sh BASE check|exp|beside|above"; exit 2
    ;;
esac
