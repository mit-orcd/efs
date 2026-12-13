#!/bin/sh
# K369 3b (MODEL, MHOLD, MREAD are also the 3c rate and read p99), how long one call keeps the pump, and the model's read p99: sh hold.sh BINDIR RUNDIR [FILES BIGDIRS REPS]
# Per repeat and memtable (4M, 64M): a fresh bulk base, then per key order 60 s of the efsd model at full create
# rate with 16 readers and a snapshot pin every 200,000 creates. MHOLD is the longest apply, apply_room and pin.
# MEMS, ORDERS, SECS and RATE (creates/s) in the environment narrow or pace the arms.
set -u
b=$1; r=$2; files=${3:-100000000}; big=${4:-4}; reps=${5:-3}
mkdir -p "$r" && cd "$r" || exit 1
ulimit -n "$(ulimit -Hn)"
t=$b/efs-kv-bench
i=1
while [ "$i" -le "$reps" ]; do
    for m in ${MEMS:-4M 64M}; do
        "$HOME/bin/edelete" --force --delete "$r/s" >/dev/null 2>&1; rm -f s.state s.kvlog
        "$t" --path "$r/s" --mode bulk --big-dirs "$big" --add-entries "$files" >base.log 2>&1 || { echo FAIL base; exit 1; }
        "$t" --path "$r/s" --memtable "$m" --order random --add-entries 3000000 >add.log 2>&1 || echo "FAIL add"
        for o in ${ORDERS:-random load interleaved=16 interleaved=256}; do
            echo "== rep$i mem$m $o $(date +%T)"
            "$t" --path "$r/s" --memtable "$m" --order "$o" --seconds "${SECS:-60}" --apply-rate "${RATE:-max}" --export-every 200000 \
                --model efsd >model.log 2>&1 || echo "FAIL model $m $o"
            grep -h '^MODEL\|^MHOLD\|^MREAD' model.log
        done
    done
    i=$((i + 1))
done
"$HOME/bin/edelete" --force --delete "$r/s" >/dev/null 2>&1; rm -f s.state s.kvlog
echo "DONE hold"
