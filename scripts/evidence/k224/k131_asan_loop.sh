#!/bin/bash
# k131_asan_loop.sh N OUT: N runs of the K131 rename driver (500 renames, four reader modes on a second mount) from the
# root of a tree built with AddressSanitizer + UBSan:
#   make -j32 all tests/faults/efsd EXTRA_DEFS='-fsanitize=address,undefined -fno-omit-frame-pointer -march=x86-64-v3 -mtune=generic' \
#        LDFLAGS='-lpthread -lm -ldl -libverbs -fsanitize=address,undefined'
# Ports 19900-19999 unless EFS_EVIDENCE_PORTS is set. One line per run: exit code, sanitizer report files so far,
# whether efs-fuse logged a fatal signal. Stops at the first sanitizer report or fatal signal. Leak detection is off.
set -u
N=${1:?usage: k131_asan_loop.sh N OUT}
out=${2:?usage: k131_asan_loop.sh N OUT}
mkdir -p "$out/reports" /tmp/efs-k224-k131 || exit 2
out=$(cd "$out" && pwd)
pgrep -u "$(id -u)" -x 'efsd|efs-fuse' > /dev/null && { echo "HOST NOT QUIET"; exit 3; }
export EFS_EVIDENCE_PORTS=${EFS_EVIDENCE_PORTS:-19900-19999} EFS_EVIDENCE_REUSE=1 TMPDIR=/tmp/efs-k224-k131
export K126_ROUNDS=500 K131_MODES=rdonly,wronly,trunc,creat
export ASAN_OPTIONS="log_path=$out/reports/asan:detect_leaks=0" UBSAN_OPTIONS="log_path=$out/reports/ubsan:print_stacktrace=1"
ok=0 runs=0
for ((i = 1; i <= N; i++)); do
    runs=$i
    start=$(date +%s)
    timeout 240 python3 scripts/evidence/k126/rename_open.py > "$out/run.out" 2>&1
    rc=$?
    reports=$(find "$out/reports" -type f | wc -l)
    fatal=$(grep -cE 'fatal SIG|AddressSanitizer|runtime error:' "$out/run.out")
    echo "run $i rc=$rc seconds=$(($(date +%s) - start)) reports=$reports fatal=$fatal $(grep -oE '"enoent": [0-9]+|"bad_content": [0-9]+' "$out/run.out" | tail -2 | tr '\n' ' ')"
    [ "$rc" = 0 ] && ok=$((ok + 1)) || cp "$out/run.out" "$out/run$i.failed.out"
    [ "$reports" = 0 ] && [ "$fatal" = 0 ] || { cp "$out/run.out" "$out/run$i.report.out"; break; }
done
echo "done: $runs runs, $ok exit 0, sanitizer report files $(find "$out/reports" -type f | wc -l)"
echo "left: procs [$(pgrep -u "$(id -u)" -x 'efsd|efs-fuse' | tr '\n' ' ')] mounts $(grep -c efs-k126ro /proc/mounts)"
