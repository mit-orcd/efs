#!/bin/sh
# K360 at a cluster's create rate, at rest, and after a kill: sh rate.sh BINDIR RUNDIR [FILES BIGDIRS]
# Per policy, on a fresh bulk-built store: 200 s of creates at 5,000/s with 16 readers (efsd model; load order,
# random, and load order with --nosync as the no-fsync control arm), then 10M load-order creates with --settle 1
# (SETTLE is how long merges went on after the last create), then per order one create run killed with SIGKILL
# after 23 s and its reopen timed three times (OPEN s=). KB per create is WRITES write_bytes / (applied_per_s * s).
set -u
me=$(cd "$(dirname "$0")" && pwd)/$(basename "$0")
b=$1; r=$2; files=${3:-100000000}; big=${4:-4}
mkdir -p "$r" && cd "$r" || exit 1
ulimit -n "$(ulimit -Hn)"
t=$b/efs-kv-bench
base() {
    "$HOME/bin/edelete" --force --delete "$r/s" >/dev/null 2>&1; rm -f s.state s.kvlog
    "$t" --path "$r/s" --mode bulk --big-dirs "$big" --add-entries "$files" >base.log 2>&1 || { echo FAIL base; exit 1; }
}
wide="mem64files1000:--memtable 64M --l0-max 1000"
[ -n "${DEFAULT_ONLY:-}" ] && wide=
for policy in "default:" "$wide"; do
    [ -n "$policy" ] || continue
    name=${policy%%:*}; flags=${policy#*:}
    for o in load random "load --nosync"; do
        echo "== rate5000 $name $o $(date +%T) load=$(cut -d' ' -f1-3 /proc/loadavg)"
        base
        # word splitting of $flags is intended
        "$t" --path "$r/s" $flags --order $o --seconds 200 --apply-rate 5000 --export-every 0 --model efsd \
            >rate.log 2>&1 || echo "FAIL rate $name $o"
        grep -h '^MODEL\|^MREAD\|^WRITES' rate.log
    done
    echo "== rest $name $(date +%T)"
    base
    "$t" --path "$r/s" $flags --settle 1 --add-entries 10000000 >"rest-$name.log" 2>&1 || echo "FAIL rest $name"
    grep -h '^PHASE\|^SETTLE\|^BYTES' "rest-$name.log"
    for o in load random; do
        echo "== kill $name $o $(date +%T)"
        base
        "$t" --path "$r/s" $flags --order "$o" --add-entries 100000000 >kill.log 2>&1 &
        pid=$!; sleep 23; kill -9 "$pid" || echo "FAIL kill: create run already gone"; wait "$pid" 2>/dev/null
        python3 "$(dirname "$me")/walbytes.py" s/wal*
        for n in 1 2 3; do
            "$t" --path "$r/s" $flags --read-random-entries 1 >open.log 2>&1
            grep -h '^OPEN\|FAIL' open.log
        done
    done
done
"$HOME/bin/edelete" --force --delete "$r/s" >/dev/null 2>&1; rm -f s.state s.kvlog
echo "DONE rate"
