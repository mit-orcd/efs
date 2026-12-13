#!/bin/sh
# K360 step 1, what the 64 MiB default costs the apply path: sh stall.sh BINDIR RUNDIR [FILES BIGDIRS MORE]
# Per memtable (4 MiB, 64 MiB) and key order: fresh bulk base, MORE creates with EFS_RAFT_OBS=1, then point reads.
# FLUSH lines: how many memtable flushes held the applier 20 ms or longer, how many over 500 ms (the low end of
# the election timeout, K367), and the longest one. The source only logs flushes of 20 ms or longer: to make
# flushes= count every flush, build a scratch copy with that >=20 in kv_compact.c changed to >=0.
# MEMS and ORDERS in the environment narrow the arms.
set -u
b=$1; r=$2; files=${3:-100000000}; big=${4:-4}; more=${5:-10000000}
mkdir -p "$r" && cd "$r" || exit 1
ulimit -n "$(ulimit -Hn)"
t=$b/efs-kv-bench
for o in ${ORDERS:-random load interleaved=16 interleaved=256}; do
    for m in ${MEMS:-4M 64M}; do
        echo "== mem$m $o $(date +%T) load=$(cut -d' ' -f1-3 /proc/loadavg)"
        "$HOME/bin/edelete" --force --delete "$r/s" >/dev/null 2>&1; rm -f s.state s.kvlog
        "$t" --path "$r/s" --mode bulk --big-dirs "$big" --add-entries "$files" >base.log 2>&1 || { echo FAIL base; exit 1; }
        EFS_RAFT_OBS=1 "$t" --path "$r/s" --memtable "$m" --order "$o" --add-entries "$more" --read-random-entries 200000 \
            >run.log 2>&1 || echo "FAIL $m $o"
        grep -h '^PHASE\|^BYTES' run.log
        grep -h '^PROG' run.log | tail -n 1 | grep -o 'n_l0=.*'
        cat s.kvlog | awk '/^kv-flush-prof:/ { split($0, a, "ms="); ms = a[2] + 0; flushes++; if (ms >= 20) n++; if (ms > 500) slow++; if (ms > max) max = ms }
            /^kv-compact: backpressure/ { bp++ } END { printf "FLUSH flushes=%d over20ms=%d over500ms=%d max_ms=%d backpressure=%d\n", flushes, n, slow, max, bp }'
    done
done
"$HOME/bin/edelete" --force --delete "$r/s" >/dev/null 2>&1; rm -f s.state s.kvlog
echo "DONE stall"
