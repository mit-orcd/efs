#!/bin/bash
# k131-wait.sh WORK [RUNS]: what the two drivers of tests/test_k131_rename_open.py
# wait for. WORK holds tree/ (built), replay.py, nofsync.c and synccount.c. Each
# driver runs in private network and mount namespaces, so no host port is opened,
# once with one round (cluster up, mounts, teardown) and once with the test's
# rounds: alone, beside disk or CPU load (replay.py's LOAD), and with the
# durability calls of the test's own processes made no-ops. WORK/k131/runs.tsv:
# case driver rounds run rc wall user sys loop (user and sys: reaped processes
# only; loop: rename_open's own timer). WORK/k131/strace-*.txt: count of durability
# calls, real and no-op (the no-op library leaves syncfs real; tracing slows the
# drivers many times over, so only the zero counts are used). WORK/k131/syncs.tsv:
# the calls and their time by the file synced, untraced, alone and beside disk load.
# RUNS=0 runs only these last two parts.
W=$(cd "$1" && pwd) || exit 2; N=${2:-3}
export EFS_FUSE_PREFIX=${EFS_FUSE_PREFIX:-$HOME/efs-deps/libfuse}
libdir=$EFS_FUSE_PREFIX/lib64; [ -d $libdir/pkgconfig ] || libdir=$EFS_FUSE_PREFIX/lib
export LD_LIBRARY_PATH=$libdir
cd "$W/tree" || exit 2
O=$W/k131; mkdir -p "$O" "$W/load" "$W/tmp"
gcc -O2 -shared -fPIC "$W/nofsync.c" -o "$W/nofsync.so" || exit 2
pids=()
load() { # MODE COUNT
    for i in $(seq $2); do
        /usr/bin/python3 -c 'import sys; sys.path.insert(0, sys.argv.pop(1)); from replay import LOAD; exec(LOAD[sys.argv.pop(1)])' \
            "$W" $1 "$W/load/$1-$tag-$i" & pids+=($!)
    done
    sleep 2
}
unload() { [ ${#pids[@]} = 0 ] || { kill "${pids[@]}"; wait "${pids[@]}" 2>/dev/null; }; pids=(); }
trap unload EXIT
drive() { # LOG TMP DRIVER ROUNDS [WRAPPER...]
    log=$1 t=$2 drv=$3 rounds=$4; shift 4
    py=scripts/evidence/k131/unlink_open.py; [ $drv = rename ] && py=scripts/evidence/k126/rename_open.py
    mkdir -p "$t"
    TMPDIR=$t K131_MODES=rdonly,wronly,trunc,creat K126_ROUNDS=$rounds K131_UNLINK_ROUNDS=$rounds \
        setpriv --pdeathsig KILL unshare -rnmpf --mount-proc --propagation slave --kill-child sh -c 'ip link set lo up && timeout 300 "$@"; exit $?' sh "$@" /usr/bin/python3 $py > "$log" 2>&1
}
for run in $(seq $N); do
    for case in alone alone-nofsync files:7 files:7-nofsync stream:2 stream:2-nofsync cpu:16; do
        wrap=(); case $case in *nofsync) wrap=(env LD_PRELOAD=$W/nofsync.so);; esac
        mode=${case%-nofsync}; tag=$run-${case/:/}
        [ $mode = alone ] || load ${mode%:*} ${mode#*:}
        for d in 'rename 1' 'rename 500' 'unlink 1' 'unlink 200'; do
            set -- $d; n=$tag-$1-$2
            TIMEFORMAT='%R %U %S'
            { time drive "$O/$n.log" "$W/tmp/$n" $1 $2 "${wrap[@]}" 2>/dev/null; } 2> "$O/$n.time"; rc=$?
            loop=$(sed -n 's/.*"seconds": \([0-9.]*\).*/\1/p' "$O/$n.log")
            read wall user sys < "$O/$n.time"
            printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' $case $1 $2 $run $rc $wall $user $sys ${loop:--} >> "$O/runs.tsv"
        done
        unload
    done
done
S='strace -f -c -w --seccomp-bpf -e trace=fsync,fdatasync,sync_file_range,msync,syncfs'
for d in 'rename 500' 'unlink 200'; do
    set -- $d
    drive "$O/strace-real-$1.log" "$W/tmp/s-real-$1" $1 $2 $S -o "$O/strace-real-$1.txt"; echo "strace real $1 rc=$?" >> "$O/progress"
    drive "$O/strace-nofsync-$1.log" "$W/tmp/s-no-$1" $1 $2 $S -o "$O/strace-nofsync-$1.txt" env LD_PRELOAD=$W/nofsync.so
    echo "strace nofsync $1 rc=$?" >> "$O/progress"
done
gcc -O2 -shared -fPIC "$W/synccount.c" -o "$W/synccount.so" -ldl || exit 2
printf 'case\trun\trc\tloop_s\traft.log calls\tus\tkv/wal calls\tus\tother fdatasync\tus\tfsync\tus\tsyncfs\tus\n' > "$O/syncs.tsv"
for run in 1 2 3; do  # untraced: calls and time per call, summed over the three members
    for case in alone files:7 stream:2; do
        tag=count-$run-${case/:/}; mkdir -p "$O/$tag"
        [ $case = alone ] || load ${case%:*} ${case#*:}
        drive "$O/$tag.log" "$W/tmp/$tag" rename 500 env LD_PRELOAD=$W/synccount.so SYNCCOUNT_DIR=$O/$tag; rc=$?
        unload
        loop=$(sed -n 's/.*"seconds": \([0-9.]*\).*/\1/p' "$O/$tag.log")
        /usr/bin/python3 -c 'import glob, struct, sys
t = [0] * 10
for p in glob.glob(sys.argv[1] + "/*"):
    t = [a + b for a, b in zip(t, struct.unpack("10Q", open(p, "rb").read()))]
print("\t".join(sys.argv[2:] + ["%d\t%.0f" % (t[i], t[i + 1] / 1e3 / max(t[i], 1)) for i in range(0, 10, 2)]))' \
            "$O/$tag" $case $run $rc ${loop:--} >> "$O/syncs.tsv"
    done
done
[ -s "$O/runs.tsv" ] && /usr/bin/python3 - "$O/runs.tsv" <<'EOF' > "$O/medians.txt"
import statistics, sys
g = {}
for line in open(sys.argv[1]):
    f = line.rstrip('\n').split('\t')
    g.setdefault(tuple(f[:3]), []).append(f)
print('case\tdriver\trounds\truns\trc!=0\twall median (min-max)\tcpu median\tloop median')
for k, v in g.items():
    wall = [float(x[5]) for x in v]
    loop = [float(x[8]) for x in v if x[8] != '-']
    print('%s\t%s\t%s\t%d\t%d\t%.1f (%.1f-%.1f)\t%.1f\t%s' % (k + (len(v), sum(x[4] != '0' for x in v),
        statistics.median(wall), min(wall), max(wall), statistics.median(float(x[6]) + float(x[7]) for x in v),
        '%.1f' % statistics.median(loop) if loop else '-')))
EOF
echo done >> "$O/progress"
