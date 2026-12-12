#!/bin/sh
# Benchmark one filled store: sh bench.sh BINDIR STORE FILES BIGDIRS OUTDIR [BURST]
# 1. full timing run (cold/warm reads, every operation and mix, reader threads)
# 2. open time after SIGKILL of the loader's own burst (by its pid)
# 3. perf record -g per operation
# Before 2: create rate while both groups export (snapshot), BURST creates; BURST * 2/3 must outlast
# the export. open_fds is the fds column of the progress lines.
set -u
b=$1; s=$2; files=$3; big=$4; o=$5; burst=${6:-2000000}
mkdir -p "$o" && cd "$o" || exit 1
ulimit -n "$(ulimit -Hn)"
cat /proc/loadavg
"$b/efs-kv-bench" bench "$s" "$files" "$big" threads >bench.log 2>bench.err || echo "FAIL bench"
grep -h "^OPEN\|^OP\|^COUNT\|^RSS\|^LOAD\|^DONE" bench.log
"$b/efs-kv-bench" load burst "$s" "$files" "$big" "$burst" "$o/snap" >snap.log 2>snap.err || echo "FAIL snaprun"
grep -h "^SNAPRUN" snap.log
echo "open_fds_max $(grep -o 'fds=[0-9]*' snap.log | cut -d= -f2 | sort -n | tail -1)"
rm -f "$o/snap.g0" "$o/snap.g2"
"$b/efs-kv-bench" load burst "$s" "$files" "$big" "$burst" >kill.log 2>kill.err &
p=$!
sleep 15
if kill -9 "$p" 2>/dev/null; then echo "SIGKILL loader pid $p after 15 s"; else echo "NOTE burst ended before the kill"; fi
wait "$p" 2>/dev/null
grep -h "^PROG" kill.log | tail -1
ls -l "$s"/*wal* "$s"/WAL* 2>/dev/null
"$b/efs-kv-bench" bench "$s" "$files" "$big" ops=none >reopen.log 2>reopen.err || echo "FAIL reopen"
grep -h "^OPEN" reopen.log
for op in lookup getattr chunkmap readdir_small readdir_big create unlink mkdir rename rename_x setattr utimens truncate pub_new pub_append mix_easy mix_hard mix_ior mix_read; do
    [ "$op" = readdir_big ] && [ "$big" = 0 ] && continue
    # -D: skip the open and the worker setup
    perf record -g -D 7000 -o "perf.$op" -- "$b/efs-kv-bench" bench "$s" "$files" "$big" "ops=$op" >"perf.$op.log" 2>/dev/null
    { echo "== $op"; perf report -i "perf.$op" --no-children -g none 2>/dev/null | grep -v '^#' | grep % | head -8; } >>perf-top.txt
    rm -f "perf.$op"
done
cat perf-top.txt
echo "DONE rung"
