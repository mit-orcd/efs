#!/bin/bash
# Evidence only (gcc 14 host; trees ~/efs-k171/tsan-old and tsan-new from git archive, clockwait_shim.c copied to
# ~/efs-k171): the identity harness under TSan, plain and with the shim preloaded into the harness binary alone.
set -u
R=$HOME/efs-k171; O=$R/logs/tsan-shim; mkdir -p "$O"
gcc -O2 -Wall -Wextra -Werror -shared -fPIC "$R/clockwait_shim.c" -o "$R/clockwait_shim.so" -ldl || exit 2
cat > "$R/shim_wrap.sh" <<'W'
#!/bin/bash
cp "$1" "$KEEP_BIN" || exit 2
exec env ${SHIM:+LD_PRELOAD=$SHIM} "$@"
W
chmod +x "$R/shim_wrap.sh"
for tree in tsan-old tsan-new; do for mode in plain shim; do
    n=$tree-$mode; mkdir -p "$O/$n.rep"
    shim=; [ $mode = shim ] && shim=$R/clockwait_shim.so
    s=$(date +%s)
    (cd "$R/$tree" && SHIM=$shim KEEP_BIN=$O/$n.bin EFS_TEST_TSAN=1 EFS_LEAK_WRAP=$R/shim_wrap.sh \
        TSAN_OPTIONS="log_path=$O/$n.rep/r halt_on_error=0 die_after_fork=0 detect_deadlocks=0 exitcode=66" \
        timeout -k 10 120 python3 tests/test_k171_append_identity.py) >"$O/$n.out" 2>&1
    rc=$?
    echo "$n rc=$rc seconds=$(($(date +%s) - s)) report_files=$(ls "$O/$n.rep" | wc -l)" \
         "races=$(cat "$O/$n.rep"/* 2>/dev/null | grep -c 'WARNING: ThreadSanitizer: data race')" \
         "double_locks=$(cat "$O/$n.rep"/* 2>/dev/null | grep -c 'WARNING: ThreadSanitizer: double lock')" \
         "shim_hits=$(grep -c 'shim: clockwait hidden' "$O/$n.out")" \
         "undefined_clockwait=$(nm -u "$O/$n.bin" | grep -c clockwait)"
    tail -1 "$O/$n.out"
done; done
