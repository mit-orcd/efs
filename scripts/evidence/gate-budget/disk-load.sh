#!/bin/bash
# disk-load.sh WORK: the two targets beside synthetic disk load, with and without
# their own durability calls. Same prerequisites as load-effect.sh.
W=$(cd "$1" && pwd) || exit 2
cd "$W/tree" || exit 2
export TMPDIR=$W/tmp; mkdir -p "$TMPDIR" "$W/disk"
gcc -O2 -shared -fPIC "$W/nofsync.c" -o "$W/nofsync.so" || exit 2
Q='EFS_QUERY_DELTA_DIRS=1 ./tests/test_query_delta'; L='./tests/test_kv_lsm'
for load in ${LOADS:-stream:1 stream:2 files:7 files:16}; do
    m=${load%:*}; n=${load#*:}
    for sync in real nofsync; do
        wrap=(); [ $sync = nofsync ] && wrap=(--wrap "env LD_PRELOAD=$W/nofsync.so")
        iostat -y -x -d 1 md0 > "$W/disk/iostat-$m-$n-$sync.txt" & io=$!
        /usr/bin/python3 "$W/replay.py" --cmds "$W/cmds.txt" --target "$Q" --target "$L" --mode $m --loaders $n --reps ${REPS:-3} "${wrap[@]}" \
            > "$W/disk/$m-$n-$sync.tsv" 2> "$W/disk/$m-$n-$sync.err"
        kill $io; wait $io 2>/dev/null
        echo "$(date +%T) $m $n $sync" >> "$W/disk/progress"
    done
done
echo done >> "$W/disk/progress"
