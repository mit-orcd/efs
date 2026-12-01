#!/bin/bash
# cmd-wait.sh WORK CASES RUNS CMD...: what a daemon test waits for. WORK holds
# tree/ (built), replay.py, nofsync.c and synccount.c. CMD runs in the tree in
# private network and mount namespaces (no host port) once per case and run.
# CASES, space separated: alone, nofsync (durability calls of the test's processes
# made no-ops), tmpfs (its TMPDIR on a private tmpfs), count (alone, calls counted),
# or a replay.py load beside it as MODE:LOOPS (files:7, stream:2, cpu:16), with
# +nofsync or +count appended. One line per run in WORK/wait.tsv: case run rc
# wall_s md0_written_MB, then for count the calls and mean microseconds of
# fdatasync raft.log, fdatasync kv/wal, other fdatasync, fsync, syncfs. The
# command's output is in WORK/wait/.
W=$(cd "$1" && pwd) || exit 2; CASES=$2; N=$3; shift 3
export EFS_FUSE_PREFIX=${EFS_FUSE_PREFIX:-$HOME/efs-deps/libfuse}
libdir=$EFS_FUSE_PREFIX/lib64; [ -d $libdir/pkgconfig ] || libdir=$EFS_FUSE_PREFIX/lib
export LD_LIBRARY_PATH=$libdir
cd "$W/tree" || exit 2
O=$W/wait; mkdir -p "$O" "$W/load" "$W/tmp"
gcc -O2 -shared -fPIC "$W/nofsync.c" -o "$W/nofsync.so" || exit 2
gcc -O2 -shared -fPIC "$W/synccount.c" -o "$W/synccount.so" -ldl || exit 2
pids=()
unload() { [ ${#pids[@]} = 0 ] || { kill "${pids[@]}"; wait "${pids[@]}" 2>/dev/null; }; pids=(); }
trap unload EXIT
written() { awk '$3 == "md0" { print $10 }' /proc/diskstats; }  # sectors
for run in $(seq $N); do
    for case in $CASES; do
        tag=$run-${case//[:+]/}-$$; t=$W/tmp/$tag; mkdir -p "$t" "$O/$tag"
        wrap=(); setup='ip link set lo up'
        case $case in
            *nofsync) wrap=(env LD_PRELOAD=$W/nofsync.so);;
            *count) wrap=(env LD_PRELOAD=$W/synccount.so SYNCCOUNT_DIR=$O/$tag);;
            tmpfs) setup="$setup && mount -t tmpfs -o size=8g tmpfs $t";;
        esac
        mode=${case%+*}
        case $mode in
            *:*) for i in $(seq ${mode#*:}); do
                     /usr/bin/python3 -c 'import sys; sys.path.insert(0, sys.argv.pop(1)); from replay import LOAD; exec(LOAD[sys.argv.pop(1)])' \
                         "$W" ${mode%:*} "$W/load/$tag-$i" & pids+=($!)
                 done; sleep 2;;
        esac
        before=$(written); s=$(date +%s.%N)
        TMPDIR=$t setpriv --pdeathsig KILL unshare -rnmpf --mount-proc --propagation slave --kill-child sh -c "$setup"' && timeout 300 "$@"; exit $?' sh "${wrap[@]}" "$@" > "$O/$tag.log" 2>&1; rc=$?
        e=$(date +%s.%N); after=$(written)
        unload
        counts=$(/usr/bin/python3 -c 'import glob, struct, sys
t = [0] * 10
for p in glob.glob(sys.argv[1] + "/*"):
    t = [a + b for a, b in zip(t, struct.unpack("10Q", open(p, "rb").read()))]
if any(t):
    print("\t".join("%d\t%.0f" % (t[i], t[i + 1] / 1e3 / max(t[i], 1)) for i in range(0, 10, 2)))' "$O/$tag")
        printf '%s\t%s\t%s\t%.2f\t%d\t%s\n' $case $run $rc $(echo "$e - $s" | bc) $(( (after - before) / 2048 )) "$counts" >> "$W/wait.tsv"
    done
done
echo done >> "$W/wait.progress"
