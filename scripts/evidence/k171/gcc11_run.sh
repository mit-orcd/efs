#!/bin/bash
# Evidence only: the unit parts of one head on a shared host where listening ports are restricted (gcc 11:
# fcstor005). Nothing of the run can open an IPv4/IPv6 socket (nonet.c; checked below), so entries that need
# TCP cannot run here. Everything is written under <dir>.
#   usage: <dir>/nonet bash gcc11_run.sh <dir> <commit>
# <dir> holds src/ (the built tree of the commit), fuse/ (libfuse prefix with lib64/pkgconfig), nonet, and
# tsan.run and asan.run: one line each, the tests/sanitizer_check.sh entries to run (the page names the
# entries left out). Results: <dir>/logs2/summary.txt (one rc= line per step), then done.
R=$1; C=$2; L=$R/logs2; mkdir -p $L $R/home $R/tmp
export EFS_FUSE_PREFIX=$R/fuse TMPDIR=$R/tmp HOME=$R/home
cd $R/src || exit 2
S=$L/summary.txt
for f in AF_INET AF_INET6; do
    python3 -c "import socket; socket.socket(socket.$f)" 2>/dev/null && { echo "FAIL: not under nonet ($f)" >$S; exit 3; }
done
{ echo "commit=$C host=$(hostname) $(uname -r) cpus=$(nproc)"; gcc --version | head -1; python3 --version; sha256sum efs-fuse efs-mgmt efsd tests/faults/efsd; } >$S
# every listening socket of this user's processes that was not there at the start (the run should make none)
ss -ltnpH | grep users: | sort >$L/listeners-before.log
( while [ ! -e $L/done ]; do ss -ltnpH | grep users: | sort | comm -13 $L/listeners-before.log - >>$L/listeners-new.log; sleep 2; done ) &
step() { local n=$1; shift; local s=$(date +%s); timeout 3600 "$@" >$L/$n.log 2>&1; local rc=$?
    echo "$n rc=$rc seconds=$(($(date +%s) - s))" >>$S; }
step tsan env EFS_SAN_ONLY="$(cat $R/tsan.run)" EFS_SAN_LOGDIR=$L/san-tsan bash tests/sanitizer_check.sh tsan
step asan env EFS_SAN_ONLY="$(cat $R/asan.run)" EFS_SAN_LOGDIR=$L/san-asan bash tests/sanitizer_check.sh asan
K=scripts/evidence/k171
step progress_mutants python3 $K/progress_mutants.py
step pool_mutants python3 $K/pool_mutants.py
for m in open_flush replay_delta drain_scratch; do step k170_${m}_mutants python3 scripts/evidence/k170/${m}_mutants.py; done
step held_unit_mutants python3 $K/held_unit_mutants.py
step k153_mutants python3 -u scripts/evidence/k153/pressure_mutants.py
# devel 9265e5116 (wave 156) and a1898c463: tests of the read path, the efficiency changes and the start-up waits that need no daemon
for t in k185_read get_integrity read_failure_admission read_refs_window client_metadata_authority \
        opid_refresh_ack report_units_fast store_mkdir k188_written_end report_retry_eof mount_identity_rpc u4_xattr_receipt xattr_rpc_identity; do
    step merged-$t python3 tests/test_$t.py
done
# devel 510e9a496 (wave 157, protocol 9), the entries that open no socket
for t in k137_status_map unlink_authority_errno report_session_admission declaration_gate_handler live_protocol_version; do
        step merged-$t python3 tests/test_$t.py
done
export TSAN_OPTIONS="halt_on_error=1 detect_deadlocks=0 exitcode=66" # the TSan loop; other steps set their own
# loaded rounds: 48 at a time on 24 cpus
loop() { # name, runs, env, test names...
    local n=$1 runs=$2 e=$3; shift 3; mkdir -p $L/loop-$n
    step loop-$n bash -c "f=\$(for i in \$(seq 1 $runs); do for t in $*; do echo \$t \$i; done; done | xargs -P 48 -n 2 sh -c 'env $e python3 tests/test_\$0.py >$L/loop-$n/\$0.\$1.log 2>&1 || echo FAILED \$0 \$1' | tee /dev/stderr | wc -l); echo runs \$(ls $L/loop-$n | wc -l) failures \$f; [ \$f -eq 0 ]"
}
rows="k171_progress k171_append_identity k171_ticket_wait k171_report_wait k171_buffer_admission put_window_deadline wb_drain_budget put_retry_budget write_budget k191_owed_abandon k170_open_flush"
loop plain 400 EFS_PLAIN=1 $rows
loop pool 400 EFS_PLAIN=1 write_queue wb_worker_budget put_pool_budget
loop tsan 100 EFS_TEST_TSAN=1 k171_progress k171_append_identity k191_owed_abandon
loop asan 100 "EFS_TEST_SANITIZE=1 EFS_SANITIZE=1" k171_progress k171_append_identity k191_owed_abandon
echo done >$L/done
