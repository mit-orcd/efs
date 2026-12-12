#!/bin/sh
# One rung on the host: sh rung.sh BINDIR RUNDIR real|bulk FILES BIGDIRS [BURST]
# real: create through the apply functions, then bulk-fill the same namespace and diff the exports.
# bulk: bulk-fill, then BURST real creates on top. Output in RUNDIR/*.log, "DONE rung" at the end.
set -u
b=$1; r=$2; how=$3; files=$4; big=$5; burst=${6:-0}
mkdir -p "$r" && cd "$r" || exit 1
{ uname -r; findmnt /data1/"$(echo "$r" | cut -d/ -f3)"; xfs_info "$(echo "$r" | cut -d/ -f1-3)"; nproc; free -g; ulimit -Hn; cat /proc/sys/kernel/perf_event_paranoid; } > host.txt 2>&1
# The shard allocator, open segments and compaction need more than 1024 descriptors (efsd raises the limit too).
ulimit -n "$(ulimit -Hn)"
step() { name=$1; shift; echo "== $name: $*"; cat /proc/loadavg; "$@" >"$name.log" 2>"$name.err" || { echo "FAIL $name"; tail -5 "$name.log" "$name.err"; echo "DONE rung FAIL"; exit 1; }; grep -h "^PLAN\|^OPEN\|^MKDIR\|^LOADED\|^DONE\|^EXPORT" "$name.log"; cat /proc/loadavg; }
# perf and a write/fsync latency sample of the loader at 90% of its TOTAL creates: sample NAME TOTAL.
# window-merges.log keeps the compaction lines logged while sampling.
sample() { ( while ! grep -q "^PROG done=$(($2 / 100 * 90)) " "$1.log" 2>/dev/null; do
        grep -q "^DONE" "$1.log" 2>/dev/null && exit 0; sleep 1; done
    p=$(pgrep -n -u "$(id -u)" -f "efs-kv-bench load $1 ") || exit 0
    a=$(wc -l <"$1.err")
    perf record -g -o perf.data -p "$p" -- sleep 20 >/dev/null 2>&1
    perf report -i perf.data --no-children -g none 2>/dev/null | grep -v '^#' | grep % | head -25 >perf-top.txt
    timeout 15 strace -f -T -yy -e trace=write,fsync,fdatasync -o strace.txt -p "$p" 2>/dev/null
    sed -n "$((a + 1)),\$p" "$1.err" >window-merges.log ) & }
if [ "$how" = real ]; then
    rm -f real.log; sample real "$files"; step real "$b/efs-kv-bench" load real "$r/real" "$files" "$big"; wait
    step bulk "$b/efs-kv-bench" load bulk "$r/bulk" "$files" "$big" 16
    step export-real "$b/efs-kv-bench" load export "$r/real" "$r/real-export"
    step export-bulk "$b/efs-kv-bench" load export "$r/bulk" "$r/bulk-export"
    for g in 0 2; do cmp real-export.g$g bulk-export.g$g && echo "SAME g$g" || echo "DIFF g$g"; done
else
    step bulk "$b/efs-kv-bench" load bulk "$r/bulk" "$files" "$big" 16
    rm -f burst.log; sample burst "$burst"; step burst "$b/efs-kv-bench" load burst "$r/bulk" "$files" "$big" "$burst"; wait
fi
du -sb "$r"/*/ 2>/dev/null
echo "DONE rung"
