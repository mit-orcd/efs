#!/bin/bash
# K171 change 1, commit 1: Linux unit run of src/client/progress.c. Run from the source root.
# usage: progress_linux.sh <log directory> <commit>
set -u
L=$1; C=$2; export TMPDIR=$HOME/efs-k171/tmp
mkdir -p "$L" "$TMPDIR"
t=tests/test_k171_progress.py
step() { # name, command...
    local name=$1; shift
    local s=$(date +%s)
    timeout 280 "$@" >"$L/$name.log" 2>&1; local rc=$?
    echo "$name rc=$rc seconds=$(( $(date +%s) - s ))" | tee -a "$L/summary.txt"
}
{ echo "commit=$C host=$(hostname) $(uname -r)"; gcc --version | head -1; python3 --version; valgrind --version; } >>"$L/summary.txt"
sha256sum src/client/progress.c src/client/progress.h $t scripts/evidence/k171/progress_mutants.py >>"$L/summary.txt"
step build make -j16 all EFS_GIT_ID="$C" EFS_GIT_DESCRIBE=k171-c1
echo "build warnings naming progress: $(grep -c 'progress\.[ch].*warning' "$L/build.log")" >>"$L/summary.txt"
step plain python3 $t
step tsan env EFS_TEST_TSAN=1 TSAN_OPTIONS="halt_on_error=0 detect_deadlocks=0 exitcode=66" python3 $t
step asan env EFS_TEST_SANITIZE=1 ASAN_OPTIONS=detect_leaks=1:detect_stack_use_after_return=1:exitcode=66 UBSAN_OPTIONS=halt_on_error=1:exitcode=67 python3 $t
step valgrind env EFS_LEAK_WRAP="valgrind --fair-sched=yes --error-exitcode=9 --leak-check=full --errors-for-leak-kinds=definite" python3 $t
step mutants python3 scripts/evidence/k171/progress_mutants.py
step loaded sh -c "seq 1 400 | xargs -P 32 -I{} sh -c 'python3 $t >/dev/null 2>&1 || echo FAILED {}' | tee /dev/stderr | wc -l | sed 's/^/failures of 400: /'"
step tsanloop sh -c "i=0; f=0; while [ \$i -lt 40 ]; do EFS_TEST_TSAN=1 TSAN_OPTIONS=detect_deadlocks=0 python3 $t >/dev/null 2>&1 || f=\$((f+1)); i=\$((i+1)); done; echo failures of 40: \$f"
echo "tsan warnings: $(grep -c 'WARNING: ThreadSanitizer' "$L/tsan.log")" >>"$L/summary.txt"
