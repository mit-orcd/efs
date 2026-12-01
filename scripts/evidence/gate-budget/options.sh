#!/bin/bash
# options.sh WORK: size two candidate fixes for the near-limit unit tests, alone
# and beside the disk load that reproduces the gate figure (files, 7 loaders):
# fixture on a tmpfs, and no 1 ms pause in the yielding KV scan. Run under
# `setpriv --pdeathsig KILL unshare -rnmpf --mount-proc --propagation slave --kill-child`
# (the tmpfs mount stays inside that namespace).
W=$(cd "$1" && pwd) || exit 2
cd "$W/tree" || exit 2
export TMPDIR=$W/tmp; mkdir -p "$TMPDIR" "$W/opt" "$W/shm"
mount -t tmpfs -o size=1g tmpfs "$W/shm" || exit 2
gcc -O2 -shared -fPIC "$W/noyield.c" -o "$W/noyield.so" || exit 2
T=('EFS_QUERY_DELTA_DIRS=1 ./tests/test_query_delta' './tests/test_kv_lsm'
   'python3 tests/test_query_sort_peak_negative.py' 'python3 tests/test_query_subtree_negative.py')
args=(); for t in "${T[@]}"; do args+=(--target "$t"); done
for m in alone files; do
    for v in disk tmpfs noyield tmpfs-noyield; do
        case $v in
            disk) wrap='';; tmpfs) wrap="env TMPDIR=$W/shm";;
            noyield) wrap="env LD_PRELOAD=$W/noyield.so";; tmpfs-noyield) wrap="env TMPDIR=$W/shm LD_PRELOAD=$W/noyield.so";;
        esac
        /usr/bin/python3 "$W/replay.py" --cmds "$W/cmds.txt" "${args[@]}" --mode $m --loaders 7 --reps 5 --wrap "$wrap" \
            > "$W/opt/$m-$v.tsv" 2> "$W/opt/$m-$v.err"
        echo "$(date +%T) $m $v" >> "$W/opt/progress"
    done
done
echo done >> "$W/opt/progress"
