#!/bin/sh
# A create-built rung beside a bulk-built one: sh rung100.sh BINDIR RUNDIR FILES BIGDIRS
# No profiler runs during the timed load. real.log holds progress and the store's merge lines (for
# split.sh). Both stores are exported (timed, cold reads not forced) and compared.
set -u
b=$1; r=$2; files=$3; big=$4
mkdir -p "$r" && cd "$r" || exit 1
ulimit -n "$(ulimit -Hn)"
{ uname -r; findmnt -T "$r"; nproc; free -g; ulimit -Hn; cat /proc/sys/kernel/perf_event_paranoid; } >host.txt 2>&1
step() { name=$1; shift; echo "== $name: $*"; cat /proc/loadavg; "$@" >"$name.log" 2>&1 || { echo "FAIL $name"; tail -5 "$name.log"; echo "DONE rung FAIL"; exit 1; }; grep -h "^PLAN\|^OPEN\|^MKDIR\|^LOADED\|^DONE\|^EXPORT" "$name.log"; cat /proc/loadavg; }
step real "$b/efs-kv-bench" load real "$r/real" "$files" "$big"
step bulk "$b/efs-kv-bench" load bulk "$r/bulk" "$files" "$big" 16
step export-real "$b/efs-kv-bench" load export "$r/real" "$r/real-export"
step export-bulk "$b/efs-kv-bench" load export "$r/bulk" "$r/bulk-export"
for g in 0 2; do cmp real-export.g$g bulk-export.g$g && echo "SAME g$g" || echo "DIFF g$g"; rm -f real-export.g$g bulk-export.g$g; done
du -sb "$r"/*/ 2>/dev/null
echo "DONE rung"
