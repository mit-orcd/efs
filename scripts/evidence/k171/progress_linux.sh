#!/bin/bash
# K171 change 1: Linux unit run of src/client/progress.c and the two job queues
# that wait with it. Run from the source root; each part is under 300 s.
# usage: progress_linux.sh <log directory> <commit> core|mutants|loops|tree|rows|rowloops|k153
#   core   build, test_wb_interface, the progress and queue tests plain and under
#          TSan, ASan/UBSan and (progress) memcheck
#   mutants after core: both mutant sets (their own part: with core they pass 280 s)
#   loops  the same tests many times, most of them under load
#   tree   after core: the unit tests that read client sources (sliced_run.py)
#   rows   after core: commit 2's other rows. Their tests under TSan and
#          ASan/UBSan, the C unit binaries, the tests the Mac cannot build, and
#          the K170 and held-unit mutants
#   k153   after core: the K153 buffer-pressure mutants
#   rowloops  the tests of commit 2's other rows, 200 times each, 32 at a time
set -u
L=$(mkdir -p "$1" && cd "$1" && pwd); C=$2; part=$3; export TMPDIR=$HOME/efs-k171/tmp
mkdir -p "$TMPDIR"
t=tests/test_k171_progress.py
pool="tests/test_write_queue.py tests/test_wb_worker_budget.py tests/test_put_pool_budget.py"
S="$L/summary-$part.txt"
step() { # name, command...
    local name=$1; shift
    local s=$(date +%s)
    timeout 280 "$@" >"$L/$name.log" 2>&1; local rc=$?
    echo "$name rc=$rc seconds=$(( $(date +%s) - s ))" | tee -a "$S"
}
{ echo "commit=$C part=$part host=$(hostname) $(uname -r)"; gcc --version | head -1; python3 --version; valgrind --version; } >>"$S"
case $part in
core)
    sha256sum src/client/progress.c src/client/progress.h src/client/write.c \
        src/client/efs_fuse/writeback.c $t $pool scripts/evidence/k171/*mutants.py >>"$S"
    step build make -j16 all EFS_GIT_ID="$C" EFS_GIT_DESCRIBE=k171-c1
    echo "build warnings naming progress: $(grep -c 'progress\.[ch].*warning' "$L/build.log")" >>"$S"
    step wb_interface ./tests/test_wb_interface
    step plain python3 $t
    step tsan env EFS_TEST_TSAN=1 TSAN_OPTIONS="halt_on_error=0 detect_deadlocks=0 exitcode=66" python3 $t
    step asan env EFS_TEST_SANITIZE=1 ASAN_OPTIONS=detect_leaks=1:detect_stack_use_after_return=1:exitcode=66 UBSAN_OPTIONS=halt_on_error=1:exitcode=67 python3 $t
    step valgrind env EFS_LEAK_WRAP="valgrind --fair-sched=yes --error-exitcode=9 --leak-check=full --errors-for-leak-kinds=definite" python3 $t
    # The two writeback tests take their flags from a compiler wrapper.
    for san in thread address,undefined; do
        mkdir -p "$L/cc-$san"
        printf '#!/bin/sh\nexec /usr/bin/gcc -g -fsanitize=%s -fno-sanitize-recover=all "$@"\n' $san >"$L/cc-$san/cc"
        chmod +x "$L/cc-$san/cc"
    done
    for p in $pool; do
        n=$(basename $p .py)
        step $n python3 $p
        case $n in
        test_put_pool_budget) ts="env EFS_TEST_TSAN=1"; as="env EFS_TEST_SANITIZE=1" ;;
        *) ts="env PATH=$L/cc-thread:$PATH"; as="env PATH=$L/cc-address,undefined:$PATH" ;;
        esac
        step $n-tsan env TSAN_OPTIONS="halt_on_error=1 detect_deadlocks=0 exitcode=66" $ts python3 $p
        step $n-asan $as python3 $p
    done
    echo "tsan warnings: $(cat "$L"/*tsan.log | grep -c 'WARNING: ThreadSanitizer')" >>"$S"
    ;;
mutants)
    step mutants python3 scripts/evidence/k171/progress_mutants.py
    step pool_mutants python3 scripts/evidence/k171/pool_mutants.py
    ;;
loops)
    mkdir -p "$L/q"
    step loaded bash -c "n=\$(seq 1 400 | xargs -P 32 -I{} sh -c 'python3 $t >/dev/null 2>&1 || echo FAILED {}' | tee /dev/stderr | wc -l); echo failures of 400: \$n; [ \$n -eq 0 ]"
    # Each of the three queue tests 400 times, 48 at a time; their output stays.
    step pool_loaded bash -c "n=\$(for i in \$(seq 1 400); do for p in $pool; do echo \$p \$i; done; done | L='$L' xargs -P 48 -n 2 sh -c 'python3 \$0 >\"\$L/q/\$(basename \$0 .py).\$1.log\" 2>&1 || echo FAILED \$0 \$1' | tee /dev/stderr | wc -l); echo failures of 1200: \$n; [ \$n -eq 0 ]"
    step tsanloop bash -c "i=0; f=0; while [ \$i -lt 40 ]; do EFS_TEST_TSAN=1 TSAN_OPTIONS=detect_deadlocks=0 python3 $t >/dev/null 2>&1 || f=\$((f+1)); i=\$((i+1)); done; echo failures of 40: \$f; [ \$f -eq 0 ]"
    ;;
tree)
    step sliced python3 scripts/evidence/k171/sliced_run.py "$L/sliced" 16 100
    ;;
rows)
    # test_bufpool_cgroup is built only: it runs inside a cgroup the host gives.
    bins="test_put_window_interface test_bufpool test_buf_memory_limit"
    step bins make -j16 libefs.a tests/test_bufpool_cgroup $(for b in $bins; do echo tests/$b; done)
    for b in $bins; do step $b ./tests/$b; done
    for n in k171_ticket_wait k171_report_wait k171_buffer_admission put_window_deadline; do
        step $n-tsan env EFS_TEST_TSAN=1 TSAN_OPTIONS="halt_on_error=1 detect_deadlocks=0 exitcode=66" python3 tests/test_$n.py
        step $n-asan env EFS_TEST_SANITIZE=1 python3 tests/test_$n.py
    done
    # FUSE-source tests that need Linux or libefs.a; those that start daemons
    # (b_geometry, k33_*, w153_formation) or bind cluster ports (qualify_driver)
    # are not unit runs. k32_entry_count links verbs.
    printf '#!/bin/sh\nexec /usr/bin/gcc "$@" -libverbs -lrdmacm\n' >"$L/ccverbs"
    chmod +x "$L/ccverbs"
    for n in alloc_value_guard apply_unsupported dir_migrate_visibility faults_env_ignored host_outbox \
        k150_collector mkdir_admission_apply namespace_bounds namespace_session_apply put_drain \
        put_ticket_batch raft_ack_window readindex_pair readindex_publish receive_persist \
        submit_unknown_tag txn_apply_exact txn_batch_apply txn_batch_mixed txn_decision_sweep \
        txn_read_authority; do
        step linux-$n python3 tests/test_$n.py
    done
    step linux-k32_entry_count env CC="$L/ccverbs" python3 tests/test_k32_entry_count.py
    step k170_mutants python3 scripts/evidence/k170/drain_scratch_mutants.py
    step held_unit_mutants python3 scripts/evidence/k171/held_unit_mutants.py
    echo "tsan warnings: $(cat "$L"/*tsan.log | grep -c 'WARNING: ThreadSanitizer')" >>"$S"
    ;;
rowloops)
    rows="k171_ticket_wait k171_report_wait k171_buffer_admission put_window_deadline wb_drain_budget put_retry_budget write_budget"
    mkdir -p "$L/r"
    step row_loaded bash -c "n=\$(for i in \$(seq 1 200); do for p in $rows; do echo \$p \$i; done; done | L='$L' xargs -P 32 -n 2 sh -c 'python3 tests/test_\$0.py >\"\$L/r/\$0.\$1.log\" 2>&1 || echo FAILED \$0 \$1' | tee /dev/stderr | wc -l); echo failures of 1400: \$n; [ \$n -eq 0 ]"
    ;;
k153)
    step k153_mutants python3 -u scripts/evidence/k153/pressure_mutants.py
    ;;
*) echo "part: core, mutants, loops, tree, rows, rowloops or k153" >&2; exit 2 ;;
esac
! grep -q 'rc=[^0]' "$S"
