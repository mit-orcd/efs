#!/bin/sh
# K369 3c, reopen time against WAL size: sh reopen.sh BINDIR RUNDIR
# 64 MiB memtable so the log left by a kill is tens of MB. Per order, three kills at different times on a fresh
# bulk-built store, each reopened three times (OPEN s=).
set -u
me=$(cd "$(dirname "$0")" && pwd)
b=$1; r=$2
mkdir -p "$r" && cd "$r" || exit 1
ulimit -n "$(ulimit -Hn)"
t=$b/efs-kv-bench
for o in load random; do
    for s in 20 23 26; do
        "$HOME/bin/edelete" --force --delete "$r/s" >/dev/null 2>&1; rm -f s.state s.kvlog
        "$t" --path "$r/s" --mode bulk --big-dirs 4 --add-entries 100000000 >base.log 2>&1 || { echo FAIL base; exit 1; }
        "$t" --path "$r/s" --memtable 64M --order "$o" --add-entries 100000000 >kill.log 2>&1 &
        pid=$!; sleep "$s"; kill -9 "$pid" || echo "FAIL kill: create run already gone"; wait "$pid" 2>/dev/null
        echo "== $o after ${s}s $(python3 "$me/walbytes.py" s/wal*)"
        for n in 1 2 3; do
            "$t" --path "$r/s" --memtable 64M --read-random-entries 1 >open.log 2>&1
            grep -h '^OPEN\|FAIL' open.log
        done
    done
done
"$HOME/bin/edelete" --force --delete "$r/s" >/dev/null 2>&1; rm -f s.state s.kvlog
echo "DONE reopen"
