#!/bin/bash
# K171 change 1: Linux unit run of src/client/progress.c and the two job queues
# that wait with it. Run from the source root; each part is under 300 s.
# usage: progress_linux.sh <log directory> <commit> core|loops|tree
#   core   build, test_wb_interface, the progress and queue tests plain and under
#          TSan, ASan/UBSan and (progress) memcheck, both mutant sets
#   loops  the same tests many times, most of them under load
#   tree   after core: the unit tests that read client sources (sliced_run.py)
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
    step mutants python3 scripts/evidence/k171/progress_mutants.py
    step pool_mutants python3 scripts/evidence/k171/pool_mutants.py
    echo "tsan warnings: $(cat "$L"/*tsan.log | grep -c 'WARNING: ThreadSanitizer')" >>"$S"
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
*) echo "part: core, loops or tree" >&2; exit 2 ;;
esac
! grep -q 'rc=[^0]' "$S"
